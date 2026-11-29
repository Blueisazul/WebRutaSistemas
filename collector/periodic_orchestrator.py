"""Orchestrator for automated unattended periodic acquisition and autopublication (TASK-R6-03).

Executes the full automated cycle:
1. Dynamic discovery of authorized periodic sources (excluding Gob.pe, manual radars, disabled).
2. Concurrency-safe staging load and incremental acquisition.
3. Structural and evidence validation (Schema 2).
4. Deterministic evaluation of the 6 objective autopublication rules.
5. Automatic promotion of eligible candidates to canonical catalog (seed + snapshot).
6. Operational tracking of retained candidates (temporary vs terminal with retry limits).
7. Atomic staging and metadata persistence.
8. Packaging integration branch and Pull Request metadata without requiring individual human reviews.

Zero SaaS dependencies (pure Python standard library).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from collector.acquisition_runner import run_pilot_acquisition
from collector.autopublish import run_autopublication
from collector.policy import get_periodic_sources, load_source_registry
from collector.staging_persistence import (
    load_staging_inbox,
    load_staging_metadata,
    save_staging_inbox,
    save_staging_metadata,
    staging_lock,
)

LIMA_TIMEZONE = timezone(timedelta(hours=-5))

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INBOX_PATH = ROOT / "data" / "candidates" / "inbox.local.json"
DEFAULT_SEED_PATH = ROOT / "data" / "opportunities.seed.json"
DEFAULT_SNAPSHOT_PATH = ROOT / "data" / "opportunities.json"
DEFAULT_METADATA_PATH = ROOT / "data" / "candidates" / "staging-metadata.json"


@dataclass
class PeriodicCycleReport:
    timestamp: str
    as_of: str
    dry_run: bool
    sources_evaluated: int = 0
    sources_succeeded: int = 0
    sources_failed: int = 0
    total_captured: int = 0
    total_filtered: int = 0
    total_discarded: int = 0
    total_duplicates: int = 0
    total_new_staged: int = 0
    total_evaluated_autopublish: int = 0
    total_promoted_canonical: int = 0
    total_retained_staging: int = 0
    promoted_opportunity_ids: list[str] = field(default_factory=list)
    retained_details: list[dict[str, Any]] = field(default_factory=list)
    integration_branch: str | None = None
    pr_eligible: bool = False
    pr_title: str | None = None
    pr_body: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "asOf": self.as_of,
            "dryRun": self.dry_run,
            "metrics": {
                "sourcesEvaluated": self.sources_evaluated,
                "sourcesSucceeded": self.sources_succeeded,
                "sourcesFailed": self.sources_failed,
                "totalCaptured": self.total_captured,
                "totalFiltered": self.total_filtered,
                "totalDiscarded": self.total_discarded,
                "totalDuplicates": self.total_duplicates,
                "totalNewStaged": self.total_new_staged,
                "totalEvaluatedAutopublish": self.total_evaluated_autopublish,
                "totalPromotedCanonical": self.total_promoted_canonical,
                "totalRetainedStaging": self.total_retained_staging,
            },
            "promotedOpportunityIds": self.promoted_opportunity_ids,
            "retainedDetailsCount": len(self.retained_details),
            "pullRequest": {
                "prEligible": self.pr_eligible,
                "integrationBranch": self.integration_branch,
                "prTitle": self.pr_title,
                "prBody": self.pr_body,
            },
            "errors": self.errors,
            "warnings": self.warnings,
        }


def execute_periodic_cycle(
    *,
    inbox_path: Path = DEFAULT_INBOX_PATH,
    seed_path: Path = DEFAULT_SEED_PATH,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    metadata_path: Path | None = None,
    fixtures_dir: Path | None = None,
    as_of: date | None = None,
    dry_run: bool = True,
    override_sources_registry: dict | None = None,
    source_ids: list[str] | None = None,
    max_promote: int | None = None,
) -> PeriodicCycleReport:
    """Executes the full 10-step unattended periodic acquisition and promotion cycle."""
    inbox_path = Path(inbox_path)
    seed_path = Path(seed_path)
    snapshot_path = Path(snapshot_path)
    if fixtures_dir is not None:
        fixtures_dir = Path(fixtures_dir)

    now_dt = datetime.now(LIMA_TIMEZONE)
    target_as_of = as_of or now_dt.date()
    now_iso = now_dt.isoformat(timespec="seconds")
    ts_branch = now_dt.strftime("%Y%m%d-%H%M%S")

    meta_file = Path(metadata_path) if metadata_path else (inbox_path.parent / "staging-metadata.json")

    if not dry_run and not inbox_path.exists():
        inbox_path.parent.mkdir(parents=True, exist_ok=True)
        save_staging_inbox(inbox_path, {"schemaVersion": 1, "candidates": []})

    report = PeriodicCycleReport(
        timestamp=now_iso,
        as_of=target_as_of.isoformat(),
        dry_run=dry_run,
    )

    # 1. Load registry and select periodic sources
    registry = override_sources_registry or load_source_registry()
    if source_ids is not None:
        eligible_sources = [s for s in registry.get("sources", []) if s.get("id") in source_ids]
    else:
        eligible_sources = get_periodic_sources(registry)

    report.sources_evaluated = len(eligible_sources)
    if not eligible_sources:
        report.warnings.append("No se identificaron fuentes autorizadas elegibles para adquisición periódica.")
    else:
        target_source_ids = [s["id"] for s in eligible_sources]

        # 2. Concurrency-safe Acquisition with incremental persistence
        try:
            acq_report = run_pilot_acquisition(
                source_ids=target_source_ids,
                inbox_path=inbox_path,
                seed_path=seed_path,
                fixtures_dir=fixtures_dir,
                as_of=target_as_of,
                dry_run=dry_run,
                override_sources_registry=registry,
                incremental=True,
                metadata_path=meta_file,
                periodic_only=True,
            )

            report.sources_succeeded = acq_report.sources_succeeded
            report.sources_failed = acq_report.sources_failed
            report.total_captured = acq_report.total_captured
            report.total_filtered = acq_report.total_filtered
            report.total_discarded = acq_report.total_discarded
            report.total_duplicates = acq_report.total_duplicates
            report.total_new_staged = acq_report.total_new_staged
            report.errors.extend(acq_report.validation_errors)
            report.warnings.extend(acq_report.validation_warnings)

        except Exception as err:
            report.errors.append(f"Error crítico durante fase de adquisición: {err}")
            return report

    # 3. Deterministic Autopublication Evaluation
    try:
        auto_report = run_autopublication(
            inbox_path=inbox_path,
            seed_path=seed_path,
            snapshot_path=snapshot_path,
            as_of=target_as_of,
            dry_run=dry_run,
            override_sources=registry,
            max_promote=max_promote,
        )

        report.total_evaluated_autopublish = auto_report.total_evaluated
        report.total_promoted_canonical = auto_report.promoted_count
        report.total_retained_staging = auto_report.retained_count
        report.promoted_opportunity_ids = auto_report.promoted_opportunity_ids
        report.errors.extend(auto_report.errors)
        if hasattr(auto_report, "warnings"):
            report.warnings.extend(auto_report.warnings)

        for ev in auto_report.evaluations:
            if ev.decision != "eligible_for_publication":
                failed_r = [k for k, v in ev.rules.items() if not v.passed]
                reasons = [v.reason for k, v in ev.rules.items() if not v.passed and v.reason]
                report.retained_details.append({
                    "candidateId": ev.candidate_id,
                    "employer": ev.employer,
                    "title": ev.title,
                    "failedRules": failed_r,
                    "reasons": reasons,
                })

    except Exception as err:
        report.errors.append(f"Error crítico durante fase de autopublicación: {err}")
        return report

    # 4. Packaging Integration Branch & Pull Request Metadata
    if report.total_promoted_canonical > 0:
        branch_name = f"integration/autopublish-{ts_branch}"
        report.integration_branch = branch_name
        report.pr_eligible = True
        report.pr_title = f"feat(catalog): auto-publish {report.total_promoted_canonical} verified opportunities ({target_as_of.isoformat()})"

        promoted_list_md = "\n".join(f"- `{op_id}`" for op_id in report.promoted_opportunity_ids)
        pr_body_lines = [
            "## Velora Automated Periodic Acquisition & Autopublication",
            "",
            f"- **Fecha de corte civil (`as_of`):** `{target_as_of.isoformat()}`",
            f"- **Oportunidades promovidas automáticamente:** {report.total_promoted_canonical}",
            f"- **Candidatos evaluados en staging:** {report.total_evaluated_autopublish}",
            f"- **Candidatos retenidos en staging:** {report.total_retained_staging}",
            f"- **Fuentes evaluadas:** {report.sources_evaluated} ({report.sources_succeeded} exitosas, {report.sources_failed} con fallos aislados)",
            "",
            "### Oportunidades Promovidas al Catálogo Canónico",
            promoted_list_md,
            "",
            "### Reglas Objetivas de Publicación Cumplidas (TASK-R6-01)",
            "1. **Fuente autorizada:** Decisión aprobada y acceso automatizado concedido.",
            "2. **URL de postulación segura:** HTTPS en lista blanca de dominios permitidos.",
            "3. **Taxonomía técnica directa:** Clasificación directa en Ingeniería de Sistemas / Software / TI.",
            "4. **Elegibilidad Perú explícita:** Verificación demostrada en territorio peruano.",
            "5. **Cero colisiones:** Deduplicación determinista sin colisión de identificadores ni firmas.",
            "6. **Vigencia y trazabilidad:** Fecha límite futura o vacante activa dentro de TTL con evidencia de campo completa.",
            "",
            "> [!NOTE]",
            "> Esta integración fue generada automáticamente de forma determinista y fail-closed por el ciclo periódico R6. "
            "No requiere revisión humana individual de cada vacante. El PR sirve como trazabilidad e integración atómica al catálogo canónico.",
        ]
        report.pr_body = "\n".join(pr_body_lines)
    else:
        report.pr_eligible = False
        report.integration_branch = None
        report.pr_title = None
        report.pr_body = None

    return report
