"""Durable, fail-closed staging persistence engine for Velora (TASK-R6-03).

Provides robust, atomic, and concurrency-controlled persistence for the candidate staging inbox,
ensuring failure recovery, corruption protection, and seamless integration between local development
and the isolated 'data-staging' Git branch in CI/CD.

Zero SaaS dependencies (pure Python standard library).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Generator

LIMA_TIMEZONE = timezone(timedelta(hours=-5))
LOCK_TIMEOUT_SECONDS = 15.0
LOCK_STALE_SECONDS = 300.0  # 5 minutes stale threshold


class StagingPersistenceError(Exception):
    """Base error for staging persistence operations."""


class StagingCorruptionError(StagingPersistenceError):
    """Raised when the staging inbox file is corrupted or structurally invalid."""


class StagingLockError(StagingPersistenceError):
    """Raised when the staging lock cannot be acquired or concurrency conflict occurs."""


class StagingTruncationError(StagingPersistenceError):
    """Raised when an attempt is made to overwrite a staging file with fewer candidates without authorization."""


def validate_staging_payload(data: Any) -> tuple[bool, list[str]]:
    """Validates structural compliance of a staging inbox payload."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return False, ["El contenido de la bandeja debe ser un objeto JSON (dict)."]

    schema_version = data.get("schemaVersion")
    if schema_version != 1:
        errors.append(f"schemaVersion debe ser exactamente 1 (encontrado: {schema_version}).")

    candidates = data.get("candidates")
    if not isinstance(candidates, list):
        errors.append("La clave 'candidates' debe ser una lista.")
        return False, errors

    for idx, cand in enumerate(candidates):
        if not isinstance(cand, dict):
            errors.append(f"El candidato en posición {idx} no es un objeto JSON.")
            continue
        c_id = cand.get("candidateId")
        if not c_id or not isinstance(c_id, str):
            errors.append(f"Candidato #{idx}: falta 'candidateId' válido.")
        s_id = cand.get("sourceId")
        if not s_id or not isinstance(s_id, str):
            errors.append(f"Candidato #{idx}: falta 'sourceId' válido.")
        proposed = cand.get("proposed")
        if not isinstance(proposed, dict) or not proposed.get("title") or not proposed.get("employer"):
            errors.append(f"Candidato #{idx} ({c_id or 'sin id'}): falta bloque 'proposed' con title y employer.")

    return len(errors) == 0, errors


def load_staging_inbox(inbox_path: Path) -> dict:
    """Safely loads and validates the staging inbox JSON.

    If the file does not exist, returns a fresh empty staging structure.
    If corrupted, raises StagingCorruptionError.
    """
    if not inbox_path.exists():
        return {"schemaVersion": 1, "candidates": []}

    try:
        raw_text = inbox_path.read_text(encoding="utf-8")
        if not raw_text.strip():
            # Empty file is treated as corrupt unless explicitly initialized
            raise StagingCorruptionError(f"Archivo de staging vacío o sin contenido: '{inbox_path}'")
        data = json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise StagingCorruptionError(f"Error de sintaxis JSON al leer '{inbox_path}': {err}") from err
    except Exception as err:
        raise StagingCorruptionError(f"Error al leer staging '{inbox_path}': {err}") from err

    is_valid, errors = validate_staging_payload(data)
    if not is_valid:
        raise StagingCorruptionError(f"Estructura inválida en staging '{inbox_path}': {'; '.join(errors[:3])}")

    return data


def save_staging_inbox(
    inbox_path: Path,
    payload: dict,
    *,
    allow_shrinkage: bool = False,
    create_backup: bool = True,
    backup_dir: Path | None = None,
) -> None:
    """Atomically persists staging inbox payload to disk with anti-corruption guards.

    Guards:
    1. Structural pre-validation: rejects invalid schema before touching disk.
    2. Anti-truncation protection: prevents accidental loss of candidates unless allow_shrinkage is True.
    3. Atomic file swap using fsync and temporary file in the same filesystem.
    4. Optional automatic backup of previous valid state.
    """
    is_valid, errors = validate_staging_payload(payload)
    if not is_valid:
        raise StagingCorruptionError(f"No se puede guardar staging inválido: {'; '.join(errors[:3])}")

    inbox_path = inbox_path.resolve()
    new_count = len(payload.get("candidates", []))

    # Anti-truncation check if target already exists
    if inbox_path.exists():
        try:
            current_data = json.loads(inbox_path.read_text(encoding="utf-8"))
            if isinstance(current_data, dict) and isinstance(current_data.get("candidates"), list):
                current_count = len(current_data["candidates"])
                if new_count < current_count and not allow_shrinkage:
                    raise StagingTruncationError(
                        f"Protección contra truncamiento: intento de guardar {new_count} candidatos "
                        f"sobreescribiendo {current_count} candidatos existentes en '{inbox_path}'. "
                        f"Para forzar esta acción pase allow_shrinkage=True."
                    )
        except StagingTruncationError:
            raise
        except Exception:
            # If current file cannot be read, proceed cautiously with atomic write
            pass

        # Create backup if requested
        if create_backup:
            _create_backup(inbox_path, backup_dir)

    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=inbox_path.parent,
        delete=False,
        suffix=".tmp",
    )
    temp_path = Path(temp_file.name)
    try:
        json.dump(payload, temp_file, indent=2, ensure_ascii=False)
        temp_file.write("\n")
        temp_file.flush()
        os.fsync(temp_file.fileno())
        temp_file.close()
        os.replace(str(temp_path), str(inbox_path))
    except Exception as err:
        if temp_path.exists():
            with contextlib.suppress(Exception):
                temp_path.unlink()
        raise StagingPersistenceError(f"Fallo al escribir atómicamente en '{inbox_path}': {err}") from err


def _create_backup(target_path: Path, backup_dir: Path | None = None) -> Path | None:
    """Creates a timestamped backup of the current target file, keeping the latest 5."""
    try:
        b_dir = backup_dir or (target_path.parent / ".backups")
        b_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(LIMA_TIMEZONE).strftime("%Y%m%d_%H%M%S_%f")
        backup_file = b_dir / f"{target_path.stem}_{ts}{target_path.suffix}"
        shutil.copy2(target_path, backup_file)

        # Cleanup: retain only 5 most recent backups
        backups = sorted(b_dir.glob(f"{target_path.stem}_*{target_path.suffix}"), key=os.path.getmtime)
        while len(backups) > 5:
            oldest = backups.pop(0)
            with contextlib.suppress(Exception):
                oldest.unlink()

        return backup_file
    except Exception:
        return None


def recover_staging_from_backup(inbox_path: Path, backup_dir: Path | None = None) -> Path | None:
    """Recovers the most recent valid backup for an inbox file if available."""
    b_dir = backup_dir or (inbox_path.parent / ".backups")
    if not b_dir.exists():
        return None

    backups = sorted(b_dir.glob(f"{inbox_path.stem}_*{inbox_path.suffix}"), key=os.path.getmtime, reverse=True)
    for b_file in backups:
        try:
            data = json.loads(b_file.read_text(encoding="utf-8"))
            is_valid, _ = validate_staging_payload(data)
            if is_valid:
                shutil.copy2(b_file, inbox_path)
                return b_file
        except Exception:
            continue
    return None


@contextlib.contextmanager
def staging_lock(
    inbox_path: Path,
    *,
    timeout_seconds: float = LOCK_TIMEOUT_SECONDS,
    stale_seconds: float = LOCK_STALE_SECONDS,
) -> Generator[Path, None, None]:
    """Context manager enforcing exclusive lock on staging inbox during acquisition runs."""
    lock_path = inbox_path.parent / f"{inbox_path.name}.lock"
    start_time = time.monotonic()
    acquired = False

    while not acquired:
        try:
            # Check for stale lock
            if lock_path.exists():
                try:
                    mtime = lock_path.stat().st_mtime
                    if (time.time() - mtime) > stale_seconds:
                        # Lock is stale; safely remove
                        with contextlib.suppress(Exception):
                            lock_path.unlink()
                except FileNotFoundError:
                    pass

            # Attempt atomic creation (O_CREAT | O_EXCL)
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                lock_data = {
                    "pid": os.getpid(),
                    "acquiredAt": datetime.now(LIMA_TIMEZONE).isoformat(),
                    "inbox": str(inbox_path),
                }
                json.dump(lock_data, f, indent=2)
                f.write("\n")
            acquired = True
        except FileExistsError:
            if time.monotonic() - start_time > timeout_seconds:
                raise StagingLockError(
                    f"No se pudo adquirir el lock de staging '{lock_path}' tras {timeout_seconds}s. "
                    f"Existe otra ejecución en curso o un lock huérfano."
                )
            time.sleep(0.2)
        except Exception as err:
            raise StagingLockError(f"Error operando lock de staging '{lock_path}': {err}") from err

    try:
        yield lock_path
    finally:
        if acquired and lock_path.exists():
            with contextlib.suppress(Exception):
                lock_path.unlink()


def load_staging_metadata(meta_path: Path) -> dict:
    """Loads execution metadata for staging acquisitions."""
    if not meta_path.exists():
        return {
            "schemaVersion": 1,
            "lastRunAt": None,
            "lastStatus": None,
            "totalRuns": 0,
            "sources": {},
        }
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schemaVersion") == 1:
            return data
    except Exception:
        pass
    return {
        "schemaVersion": 1,
        "lastRunAt": None,
        "lastStatus": None,
        "totalRuns": 0,
        "sources": {},
    }


def save_staging_metadata(meta_path: Path, metadata: dict) -> None:
    """Atomically persists staging metadata."""
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=meta_path.parent,
        delete=False,
        suffix=".tmp",
    )
    temp_path = Path(temp_file.name)
    try:
        json.dump(metadata, temp_file, indent=2, ensure_ascii=False)
        temp_file.write("\n")
        temp_file.flush()
        os.fsync(temp_file.fileno())
        temp_file.close()
        os.replace(str(temp_path), str(meta_path))
    except Exception as err:
        if temp_path.exists():
            with contextlib.suppress(Exception):
                temp_path.unlink()
        raise StagingPersistenceError(f"Fallo al guardar metadata en '{meta_path}': {err}") from err
