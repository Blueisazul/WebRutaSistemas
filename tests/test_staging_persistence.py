"""Unit tests for staging persistence, corruption guards, and locking (TASK-R6-03)."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from collector.staging_persistence import (
    StagingCorruptionError,
    StagingLockError,
    StagingTruncationError,
    load_staging_inbox,
    load_staging_metadata,
    recover_staging_from_backup,
    save_staging_inbox,
    save_staging_metadata,
    staging_lock,
    validate_staging_payload,
)


class TestStagingPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.td.name)
        self.inbox_file = self.tmp_dir / "inbox.json"
        self.meta_file = self.tmp_dir / "staging-metadata.json"

    def tearDown(self) -> None:
        self.td.cleanup()

    def test_load_non_existent_returns_empty_schema_payload(self) -> None:
        payload = load_staging_inbox(self.inbox_file)
        self.assertEqual(payload, {"schemaVersion": 1, "candidates": []})

    def test_load_valid_inbox(self) -> None:
        valid_data = {
            "schemaVersion": 1,
            "candidates": [
                {
                    "candidateId": "CAND-001",
                    "sourceId": "lever-kavak",
                    "proposed": {"title": "Backend Dev", "employer": "Kavak"},
                }
            ],
        }
        self.inbox_file.write_text(json.dumps(valid_data), encoding="utf-8")
        loaded = load_staging_inbox(self.inbox_file)
        self.assertEqual(len(loaded["candidates"]), 1)
        self.assertEqual(loaded["candidates"][0]["candidateId"], "CAND-001")

    def test_load_corrupted_json_raises_corruption_error(self) -> None:
        self.inbox_file.write_text("NOT A JSON {{{", encoding="utf-8")
        with self.assertRaises(StagingCorruptionError):
            load_staging_inbox(self.inbox_file)

    def test_load_empty_file_raises_corruption_error(self) -> None:
        self.inbox_file.write_text("   \n", encoding="utf-8")
        with self.assertRaises(StagingCorruptionError):
            load_staging_inbox(self.inbox_file)

    def test_save_atomic_and_read_back(self) -> None:
        payload = {
            "schemaVersion": 1,
            "candidates": [
                {
                    "candidateId": "CAND-ABC",
                    "sourceId": "lever-fintual",
                    "proposed": {"title": "SRE", "employer": "Fintual"},
                }
            ],
        }
        save_staging_inbox(self.inbox_file, payload, create_backup=False)
        self.assertTrue(self.inbox_file.exists())
        loaded = load_staging_inbox(self.inbox_file)
        self.assertEqual(loaded["candidates"][0]["candidateId"], "CAND-ABC")

    def test_anti_truncation_guard_prevents_accidental_candidate_loss(self) -> None:
        initial_payload = {
            "schemaVersion": 1,
            "candidates": [
                {"candidateId": f"CAND-{i}", "sourceId": "lever-kavak", "proposed": {"title": "Dev", "employer": "K"}}
                for i in range(5)
            ],
        }
        save_staging_inbox(self.inbox_file, initial_payload)

        # Attempt to save payload with only 2 candidates without allow_shrinkage
        shrunk_payload = {
            "schemaVersion": 1,
            "candidates": [
                {"candidateId": "CAND-0", "sourceId": "lever-kavak", "proposed": {"title": "Dev", "employer": "K"}}
            ],
        }
        with self.assertRaises(StagingTruncationError):
            save_staging_inbox(self.inbox_file, shrunk_payload, allow_shrinkage=False)

        # Verify initial file was NOT corrupted or overwritten
        current = load_staging_inbox(self.inbox_file)
        self.assertEqual(len(current["candidates"]), 5)

        # Verify saving with allow_shrinkage=True succeeds
        save_staging_inbox(self.inbox_file, shrunk_payload, allow_shrinkage=True)
        self.assertEqual(len(load_staging_inbox(self.inbox_file)["candidates"]), 1)

    def test_backup_creation_and_recovery(self) -> None:
        payload1 = {
            "schemaVersion": 1,
            "candidates": [
                {"candidateId": "CAND-BACKUP-1", "sourceId": "lever-kavak", "proposed": {"title": "QA", "employer": "K"}}
            ],
        }
        payload2 = {
            "schemaVersion": 1,
            "candidates": [
                {"candidateId": "CAND-BACKUP-1", "sourceId": "lever-kavak", "proposed": {"title": "QA", "employer": "K"}},
                {"candidateId": "CAND-BACKUP-2", "sourceId": "lever-kavak", "proposed": {"title": "Dev", "employer": "K"}},
            ],
        }
        # First write creates initial file
        save_staging_inbox(self.inbox_file, payload1, create_backup=True)
        # Second write backs up payload1 before overwriting
        save_staging_inbox(self.inbox_file, payload2, create_backup=True)

        # Corrupt the main file
        self.inbox_file.write_text("CORRUPTED!!", encoding="utf-8")
        with self.assertRaises(StagingCorruptionError):
            load_staging_inbox(self.inbox_file)

        # Recover from backup
        recovered_file = recover_staging_from_backup(self.inbox_file)
        self.assertIsNotNone(recovered_file)
        loaded = load_staging_inbox(self.inbox_file)
        self.assertEqual(len(loaded["candidates"]), 1)
        self.assertEqual(loaded["candidates"][0]["candidateId"], "CAND-BACKUP-1")

    def test_staging_lock_prevents_concurrent_runs(self) -> None:
        # Initial lock acquisition
        with staging_lock(self.inbox_file, timeout_seconds=1.0) as lock_path:
            self.assertTrue(lock_path.exists())
            # Attempt to acquire same lock with short timeout should fail
            with self.assertRaises(StagingLockError):
                with staging_lock(self.inbox_file, timeout_seconds=0.2):
                    pass
        # Once context exited, lockfile should be cleanly unlinked
        self.assertFalse(lock_path.exists())

    def test_staging_lock_cleans_stale_lock(self) -> None:
        lock_path = self.inbox_file.parent / f"{self.inbox_file.name}.lock"
        lock_path.write_text(json.dumps({"pid": 999999, "acquiredAt": "2026-01-01T00:00:00"}), encoding="utf-8")
        # Set old mtime to simulate stale lock (> stale_seconds)
        past_time = time.time() - 400.0
        os.utime(str(lock_path), (past_time, past_time))

        # Acquiring with stale_seconds=300 should clear it and acquire
        with staging_lock(self.inbox_file, timeout_seconds=1.0, stale_seconds=300.0):
            self.assertTrue(lock_path.exists())

    def test_metadata_persistence(self) -> None:
        meta = load_staging_metadata(self.meta_file)
        self.assertEqual(meta["totalRuns"], 0)
        meta["totalRuns"] = 3
        meta["sources"]["test-source"] = {"lastStatus": "success", "captured": 5}
        save_staging_metadata(self.meta_file, meta)

        loaded = load_staging_metadata(self.meta_file)
        self.assertEqual(loaded["totalRuns"], 3)
        self.assertEqual(loaded["sources"]["test-source"]["captured"], 5)


if __name__ == "__main__":
    unittest.main()
