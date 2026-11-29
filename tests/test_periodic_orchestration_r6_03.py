"""Integration tests for periodic acquisition, incremental recovery, autopublish rules, and workflow configuration (TASK-R6-03)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from collector.periodic_orchestrator import execute_periodic_cycle
from collector.policy import get_periodic_sources, is_periodic_acquisition_eligible, load_source_registry
from collector.staging_persistence import load_staging_inbox, load_staging_metadata, save_staging_inbox

TODAY = date(2026, 11, 29)
ROOT = Path(__file__).resolve().parents[1]
FIXTURES_ATS_DIR = ROOT / "tests" / "fixtures" / "ats"
SEED_PATH = ROOT / "data" / "opportunities.seed.json"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "periodic-acquisition.yml"


class TestPeriodicOrchestrationR603(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.td.name)
        self.inbox_file = self.tmp_dir / "inbox.json"
        self.seed_file = self.tmp_dir / "opportunities.seed.json"
        self.snapshot_file = self.tmp_dir / "opportunities.json"
        self.meta_file = self.tmp_dir / "staging-metadata.json"

        # Initialize minimal seed
        seed_data = {
            "schemaVersion": 2,
            "generatedAt": "2026-11-29T10:00:00-05:00",
            "verificationTtlDays": 14,
            "timezone": "America/Lima",
            "sourceNote": "Test seed",
            "opportunities": [
                {
                    "id": "OP-001",
                    "title": "Practicante TI",
                    "employer": "Empresa Test",
                    "sourceUrl": "https://example.com/job1",
                    "applyUrl": "https://example.com/apply1",
                    "opportunityStatus": "open",
                    "publicationStatus": "active",
                    "verificationStatus": "verified",
                    "deadline": "2026-12-31",
                    "requisition": "REQ-001",
                }
            ],
        }
        self.seed_file.write_text(json.dumps(seed_data), encoding="utf-8")
        self.snapshot_file.write_text(json.dumps(seed_data), encoding="utf-8")
        self.inbox_file.write_text(json.dumps({"schemaVersion": 1, "candidates": []}), encoding="utf-8")

    def tearDown(self) -> None:
        self.td.cleanup()

    def test_policy_source_filtering_strictly_excludes_unauthorized_and_on_demand(self) -> None:
        reg = load_source_registry()
        periodic = get_periodic_sources(reg)
        periodic_ids = {s["id"] for s in periodic}

        # 1. Gob.pe / INDECOPI MUST be excluded per Decision 6 (on-demand only)
        self.assertNotIn("gobpe-indecopi-convocatorias", periodic_ids)
        is_ok, reason = is_periodic_acquisition_eligible(
            {"id": "gobpe-indecopi-convocatorias", "enabled": True, "decision": "approved", "automatedAccessStatus": "approved", "operationMode": "on_demand"}
        )
        self.assertFalse(is_ok)
        self.assertEqual(reason, "on_demand_only_decision_6")

        # 2. Secondary radars MUST be excluded (manual radar only)
        self.assertNotIn("postulate-pe-radar", periodic_ids)
        self.assertNotIn("laboral-pe-radar", periodic_ids)

        # 3. Withdrawn Greenhouse sources MUST be excluded
        self.assertNotIn("greenhouse-canonical", periodic_ids)
        self.assertNotIn("greenhouse-encora", periodic_ids)

        # 4. Authorized sources MUST be included
        self.assertIn("lever-fintual", periodic_ids)
        self.assertIn("lever-kavak", periodic_ids)
        self.assertIn("stefanini-hiringroom", periodic_ids)
        self.assertIn("canvia-hiringroom", periodic_ids)

    def test_incremental_persistence_retains_prior_source_when_later_source_fails(self) -> None:
        """Simulates Source 1 (lever-kavak) succeeding and persisting, while Source 2 throws a parsing/network error."""
        # Create a mock fixtures directory with fixture for lever-kavak, but malformed for lever-fintual
        fixtures_dir = self.tmp_dir / "fixtures"
        fixtures_dir.mkdir()
        kavak_fixture = (FIXTURES_ATS_DIR / "lever-kavak.json").read_text(encoding="utf-8")
        (fixtures_dir / "lever-kavak.json").write_text(kavak_fixture, encoding="utf-8")
        (fixtures_dir / "lever-fintual.json").write_text("MALFORMED JSON {{{", encoding="utf-8")

        # Run cycle with apply mode
        report = execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            metadata_path=self.meta_file,
            fixtures_dir=fixtures_dir,
            as_of=TODAY,
            dry_run=False,
            source_ids=["lever-kavak", "lever-fintual"],
        )

        # lever-kavak should succeed, lever-fintual should fail
        self.assertEqual(report.sources_succeeded, 1)
        self.assertEqual(report.sources_failed, 1)

        # Candidates from lever-kavak MUST be durably persisted in inbox.json despite lever-fintual failure
        staged = load_staging_inbox(self.inbox_file)
        self.assertGreaterEqual(len(staged["candidates"]), 1)
        self.assertEqual(staged["candidates"][0]["sourceId"], "lever-kavak")

        # Metadata should record lever-kavak as success
        meta = load_staging_metadata(self.meta_file)
        self.assertIn("lever-kavak", meta["sources"])
        self.assertEqual(meta["sources"]["lever-kavak"]["lastStatus"], "success")

    def test_idempotence_second_run_produces_zero_duplicate_candidates(self) -> None:
        """Running periodic cycle twice against unchanged sources produces 0 duplicate candidates."""
        # First run with lever-kavak fixture
        rep1 = execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            metadata_path=self.meta_file,
            fixtures_dir=FIXTURES_ATS_DIR,
            as_of=TODAY,
            dry_run=False,
            source_ids=["lever-kavak"],
        )
        self.assertEqual(rep1.total_new_staged, 1)

        # Second run with same fixture
        rep2 = execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            metadata_path=self.meta_file,
            fixtures_dir=FIXTURES_ATS_DIR,
            as_of=TODAY,
            dry_run=False,
            source_ids=["lever-kavak"],
        )
        self.assertEqual(rep2.total_new_staged, 0)
        self.assertGreaterEqual(rep2.total_duplicates, 1)
        self.assertEqual(len(load_staging_inbox(self.inbox_file)["candidates"]), 1)

    def test_retained_candidate_operational_review_tracking_and_retry_limits(self) -> None:
        """Verifies that non-promoted candidates receive operationalReview and transition to terminal when limits exceeded."""
        cand_temporary = {
            "candidateId": "CAND-TEMP-001",
            "sourceId": "lever-kavak",
            "sourceUrl": "https://jobs.lever.co/kavak/001",
            "capturedAt": "2026-11-29T10:00:00-05:00",
            "captureMethod": "automated",
            "proposed": {
                "title": "Software Engineer",
                "employer": "Kavak",
                "location": "Worldwide Remote",  # Missing explicit Peru keyword
                "sourceUrl": "https://jobs.lever.co/kavak/001",
                "applyUrl": "https://jobs.lever.co/kavak/001/apply",
                "deadline": "2026-12-25",
                "externalReference": "kavak-001",
            },
            "fieldEvidence": [
                {"field": "title", "url": "https://jobs.lever.co/kavak/001", "observedAt": "2026-11-29T10:00:00-05:00"},
                {"field": "applyUrl", "url": "https://jobs.lever.co/kavak/001", "observedAt": "2026-11-29T10:00:00-05:00"},
            ],
        }
        save_staging_inbox(self.inbox_file, {"schemaVersion": 1, "candidates": [cand_temporary]})

        # Run cycle (without acquisition by passing empty source_ids)
        report = execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            fixtures_dir=FIXTURES_ATS_DIR,
            as_of=TODAY,
            dry_run=False,
            source_ids=[],
        )

        self.assertEqual(report.total_promoted_canonical, 0)
        self.assertEqual(report.total_retained_staging, 1)

        staged = load_staging_inbox(self.inbox_file)
        cand = staged["candidates"][0]
        self.assertIn("operationalReview", cand)
        op_rev = cand["operationalReview"]
        self.assertFalse(op_rev["isTerminal"])
        self.assertEqual(op_rev["retryCount"], 1)
        self.assertIn("rule4_peru_eligibility", op_rev["failedRules"])
        self.assertEqual(cand["editorialReview"]["status"], "pending_review")

        # Simulate reaching max retries (retryCount = 4 before next evaluation)
        cand["operationalReview"]["retryCount"] = 4
        save_staging_inbox(self.inbox_file, {"schemaVersion": 1, "candidates": [cand]}, allow_shrinkage=True)

        # Run cycle again: retryCount becomes 5 -> should transition to terminal rejected
        execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            fixtures_dir=FIXTURES_ATS_DIR,
            as_of=TODAY,
            dry_run=False,
            source_ids=[],
        )

        staged_updated = load_staging_inbox(self.inbox_file)
        cand_updated = staged_updated["candidates"][0]
        self.assertTrue(cand_updated["operationalReview"]["isTerminal"])
        self.assertEqual(cand_updated["operationalReview"]["lastEvaluation"], "REJECTED_TERMINAL")
        self.assertEqual(cand_updated["editorialReview"]["status"], "rejected")

    def test_pull_request_metadata_packaging_avoids_empty_prs(self) -> None:
        """When 0 opportunities are promoted, pr_eligible MUST be False to prevent empty PRs."""
        report = execute_periodic_cycle(
            inbox_path=self.inbox_file,
            seed_path=self.seed_file,
            snapshot_path=self.snapshot_file,
            fixtures_dir=FIXTURES_ATS_DIR,
            as_of=TODAY,
            dry_run=True,
            source_ids=[],
        )
        self.assertFalse(report.pr_eligible)
        self.assertIsNone(report.integration_branch)
        self.assertIsNone(report.pr_title)

    def test_workflow_yaml_structure_and_constraints(self) -> None:
        """Verifies syntax, cron timing, permissions, and concurrency of periodic-acquisition.yml."""
        self.assertTrue(WORKFLOW_PATH.exists(), f"Workflow file missing: {WORKFLOW_PATH}")
        content = WORKFLOW_PATH.read_text(encoding="utf-8")

        # Check schedule: Tuesday & Friday at 11:00 UTC (06:00 Lima)
        self.assertIn('"0 11 * * 2,5"', content)

        # Check permissions: contents: write, pull-requests: write
        self.assertIn("contents: write", content)
        self.assertIn("pull-requests: write", content)

        # Check concurrency
        self.assertIn("group: periodic-acquisition", content)
        self.assertIn("cancel-in-progress: false", content)

        # Check data-staging branch reference
        self.assertIn("data-staging", content)

        # Check timeout
        self.assertIn("timeout-minutes: 30", content)

        # Check hardening: no raw input interpolation in run script
        self.assertNotIn("python scripts/editorial_cli.py periodic-cycle $APPLY_FLAG", content)
        self.assertIn("python \"${CMD_ARGS[@]}\"", content)
        self.assertIn("INPUT_SOURCE: ${{ github.event.inputs.source }}", content)
        self.assertIn("INPUT_AS_OF: ${{ github.event.inputs.as_of }}", content)
        self.assertIn("set -euo pipefail", content)

        # Check hardening: remote URL for data-staging directly targets GitHub
        self.assertIn("REMOTE_URL=\"https://x-access-token:${GH_TOKEN}@github.com/${REPO_NAME}.git\"", content)
        self.assertIn("git clone --branch data-staging --single-branch \"$REMOTE_URL\" \"$STAGING_DIR\"", content)


if __name__ == "__main__":
    unittest.main()
