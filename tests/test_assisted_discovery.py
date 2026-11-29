"""Suite de pruebas unitarias y de integración para el piloto de descubrimiento asistido (TASK-R5-04-02).

Evalúa:
1. Registro de metadatos permitidos exclusivamente desde fuentes secundarias autorizadas (postulate.pe y laboral.pe).
2. Rechazo de URLs no HTTPS o hosts no autorizados.
3. Prohibición estricta de capturar descripciones extensas, requisitos o textos secundarios.
4. Separación absoluta entre fuente secundaria y fuente oficial primaria.
5. Imposibilidad de certificar verificación sin evidencia primaria oficial.
6. Manejo de estados de descarte (rejected_unreachable, rejected_expired, etc.).
7. Conversión determinista a Candidate Schema 2 con trazabilidad de procedencia.
8. Deduplicación y detección de colisiones contra staging y catálogo canónico.
9. Imposibilidad de autopublicación o escritura directa al catálogo canónico.
10. Operación integral de la CLI (radar-record, radar-verify, radar-promote).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

from collector.assisted_discovery import (
    AUTHORIZED_RADAR_SOURCES,
    MAX_SHORT_TITLE_LENGTH,
    check_radar_duplicates,
    create_candidate_from_verified_radar,
    generate_radar_id,
    record_radar_discovery,
    validate_radar_entry,
    verify_radar_discovery,
)
from collector.autopublish import evaluate_candidate_for_autopublication
from collector.policy import find_source, load_source_registry
from scripts.editorial_cli import main as cli_main
from validate_candidates import validate_payload


class TestAssistedDiscoveryPilot(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = load_source_registry()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.radar_file = Path(self.temp_dir.name) / "test_radar.json"
        self.inbox_file = Path(self.temp_dir.name) / "test_inbox.json"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # 1. Registro con metadatos permitidos y fuentes autorizadas
    # =========================================================================

    def test_record_discovery_postulate_pe_success(self) -> None:
        """Verifica registro válido de metadatos permitidos para postulate.pe."""
        entry = record_radar_discovery(
            radar_source="postulate.pe",
            secondary_url="https://postulate.pe/convocatoria/especialista-en-sistemas-sunarp-12345",
            process_code="CAS N° 015-2026",
            entity="SUNARP",
            short_title="Especialista en Sistemas e Infraestructura",
            official_url="https://www.gob.pe/institucion/sunarp/convocatorias",
            notes="Identificado en radar manual; vacante afín a nube y redes.",
        )
        self.assertTrue(entry["radarId"].startswith("RADAR-POSTULATE-"))
        self.assertEqual(entry["radarSource"], "postulate.pe")
        self.assertEqual(entry["verificationStatus"], "unverified")
        self.assertIsNone(entry["verifiedAt"])
        self.assertIsNone(entry["officialEvidence"])

    def test_record_discovery_laboral_pe_success(self) -> None:
        """Verifica registro válido de metadatos permitidos para laboral.pe."""
        entry = record_radar_discovery(
            radar_source="laboral.pe",
            secondary_url="https://laboral.pe/oferta/desarrollador-backend-python-bcrp-9876",
            process_code="PROCESO N° 045-2026",
            entity="Banco Central de Reserva del Perú (BCRP)",
            short_title="Desarrollador Backend Python Senior",
            official_url="https://www.bcrp.gob.pe/transparencia/oportunidades-laborales.html",
        )
        self.assertTrue(entry["radarId"].startswith("RADAR-LABORAL-"))
        self.assertEqual(entry["radarSource"], "laboral.pe")
        self.assertEqual(entry["verificationStatus"], "unverified")

    # =========================================================================
    # 2. Rechazo de fuentes no autorizadas y URLs inválidas
    # =========================================================================

    def test_reject_unauthorized_secondary_source(self) -> None:
        """Rechaza portales secundarios no contemplados en la autorización del propietario."""
        with self.assertRaises(ValueError) as ctx:
            record_radar_discovery(
                radar_source="portaldesconocido.com",
                secondary_url="https://portaldesconocido.com/convocatoria-123",
            )
        self.assertIn("Fuente secundaria 'portaldesconocido.com' no autorizada", str(ctx.exception))

    def test_reject_non_https_or_mismatched_url(self) -> None:
        """Rechaza URLs que no usen HTTPS o cuyo host no corresponda a la fuente."""
        # HTTP inseguro
        with self.assertRaises(ValueError) as ctx:
            record_radar_discovery(
                radar_source="postulate.pe",
                secondary_url="http://postulate.pe/convocatoria-insegura",
            )
        self.assertIn("secondaryUrl debe ser una URL HTTPS válida", str(ctx.exception))

        # Host no correspondiente
        with self.assertRaises(ValueError) as ctx:
            record_radar_discovery(
                radar_source="postulate.pe",
                secondary_url="https://otrodominio.com/convocatoria",
            )
        self.assertIn("no corresponde a los hosts permitidos", str(ctx.exception))

    # =========================================================================
    # 3. Prohibición estricta de almacenar contenidos descriptivos secundarios
    # =========================================================================

    def test_reject_prohibited_content_fields(self) -> None:
        """Verifica que el validador rechace campos de contenido descriptivo (violación de restricciones)."""
        bad_entry = {
            "radarId": "RADAR-TEST-001",
            "radarSource": "postulate.pe",
            "secondaryUrl": "https://postulate.pe/convocatoria/test",
            "detectedAt": "2026-11-26T20:00:00-05:00",
            "verificationStatus": "unverified",
            "description": "Texto extenso copiado del portal secundario...",  # PROHIBIDO
        }
        is_valid, errors = validate_radar_entry(bad_entry)
        self.assertFalse(is_valid)
        self.assertTrue(any("Violación de restricciones" in e for e in errors))

    def test_reject_oversized_short_title(self) -> None:
        """Rechaza títulos que intenten introducir descripciones extensas encubiertas."""
        oversized = "A" * (MAX_SHORT_TITLE_LENGTH + 1)
        with self.assertRaises(ValueError) as ctx:
            record_radar_discovery(
                radar_source="postulate.pe",
                secondary_url="https://postulate.pe/convocatoria/test",
                short_title=oversized,
            )
        self.assertIn(f"shortTitle excede el límite de {MAX_SHORT_TITLE_LENGTH}", str(ctx.exception))

    # =========================================================================
    # 4. Separación de fuente secundaria y obligatoriedad de evidencia oficial
    # =========================================================================

    def test_cannot_verify_without_primary_official_url(self) -> None:
        """Un candidato no puede pasar a 'verified_official' sin officialUrl ni officialEvidence."""
        entry = record_radar_discovery(
            radar_source="laboral.pe",
            secondary_url="https://laboral.pe/oferta/test-01",
            short_title="Programador",
        )
        # Intento de marcar como verified_official sin official_url
        with self.assertRaises(ValueError) as ctx:
            verify_radar_discovery(entry, status="verified_official", official_url="")
        self.assertIn("sin una URL oficial primaria", str(ctx.exception))

    def test_reject_identical_secondary_and_official_url(self) -> None:
        """La URL oficial no puede ser la misma URL del agregador secundario."""
        entry = record_radar_discovery(
            radar_source="postulate.pe",
            secondary_url="https://postulate.pe/convocatoria/test-02",
        )
        with self.assertRaises(ValueError) as ctx:
            verify_radar_discovery(
                entry,
                status="verified_official",
                official_url="https://postulate.pe/convocatoria/test-02",
                official_evidence={"title": "Ingeniero", "employer": "MTC", "applyUrl": "https://mtc.gob.pe"},
            )
        self.assertIn("officialUrl no puede ser idéntica a secondaryUrl", str(ctx.exception))

    # =========================================================================
    # 5. Tratamiento de candidatos no verificados o descartados
    # =========================================================================

    def test_handling_unreachable_and_expired_states(self) -> None:
        """Verifica el registro correcto de estados de descarte sin promoverlos a staging."""
        entry = record_radar_discovery(
            radar_source="postulate.pe",
            secondary_url="https://postulate.pe/convocatoria/proceso-inactivo",
        )
        # Simular que la fuente oficial está caída o devuelve 404
        unreachable = verify_radar_discovery(
            entry,
            status="rejected_unreachable",
            official_url="https://www.gob.pe/entidad/no-existe",
            notes="Error HTTP 404 en el portal oficial de la entidad convocante",
        )
        self.assertEqual(unreachable["verificationStatus"], "rejected_unreachable")

        # Intentar convertir entrada inalcanzable en candidato de staging debe fallar
        with self.assertRaises(ValueError) as ctx:
            create_candidate_from_verified_radar(unreachable)
        self.assertIn("Solo se pueden promover candidatos con estado 'verified_official'", str(ctx.exception))

    # =========================================================================
    # 6. Conversión a Candidate Schema 2 y trazabilidad
    # =========================================================================

    def test_convert_verified_radar_to_candidate_schema_2(self) -> None:
        """Verifica que una entrada verificada genere un candidato conforme con Schema 2 y trazabilidad."""
        entry = record_radar_discovery(
            radar_source="postulate.pe",
            secondary_url="https://postulate.pe/convocatoria/analista-qa-indecopi",
            process_code="CAS N° 030-2026",
            entity="INDECOPI",
            short_title="Analista de Calidad y Pruebas de Software",
        )
        verified = verify_radar_discovery(
            entry,
            status="verified_official",
            official_url="https://oportunidadeslaborales.indecopi.gob.pe/convocatorias-cas/detalle-030-2026",
            official_evidence={
                "title": "Analista de Aseguramiento de Calidad de Software (QA)",
                "employer": "Instituto Nacional de Defensa de la Competencia y de la Protección de la Propiedad Intelectual (INDECOPI)",
                "publisher": "INDECOPI",
                "applyUrl": "https://oportunidadeslaborales.indecopi.gob.pe/postulacion/030-2026",
                "deadline": "2026-12-15",
                "publishedAt": "2026-11-20",
                "location": "Lima, Perú",
                "salary": "S/. 5,500.00",
                "requirements": "Bachiller en Ingeniería de Sistemas o Computación. 2 años de experiencia en automatización de pruebas.",
                "laborRegime": "CAS (D. Leg. 1057)",
            },
            notes="Bases oficiales contrastadas en el portal de INDECOPI.",
        )

        candidate = create_candidate_from_verified_radar(verified, source_id="gobpe-indecopi-convocatorias")

        # Comprobación de campos esenciales de Candidate Schema 2
        self.assertTrue(candidate["candidateId"].startswith("CAND-PE-"))
        self.assertEqual(candidate["sourceId"], "gobpe-indecopi-convocatorias")
        self.assertEqual(candidate["sourceUrl"], "https://oportunidadeslaborales.indecopi.gob.pe/convocatorias-cas/detalle-030-2026")
        self.assertEqual(candidate["captureMethod"], "manual")
        self.assertEqual(candidate["editorialReview"]["status"], "pending_review")
        self.assertIn("Descubierto mediante radar asistido en postulate.pe", candidate["editorialReview"]["decisionNote"])

        # Field evidence debe apuntar estrictamente a la fuente oficial, nunca a postulate.pe
        for fe in candidate["fieldEvidence"]:
            self.assertNotIn("postulate.pe", fe["url"])
            self.assertTrue(fe["url"].startswith("https://oportunidadeslaborales.indecopi.gob.pe"))

        # Validar candidato mediante validador oficial de Velora
        inbox_payload = {"schemaVersion": 1, "candidates": [candidate]}
        val_errors, val_warnings = validate_payload(inbox_payload, sources=self.sources, today=date.today())
        self.assertEqual(val_errors, [])

    # =========================================================================
    # 7. Deduplicación y detección de colisiones
    # =========================================================================

    def test_check_radar_duplicates(self) -> None:
        """Verifica la detección de duplicados frente a la bandeja local y catálogo canónico."""
        existing_candidate = {
            "candidateId": "CAND-EXISTING-01",
            "sourceId": "laboral.pe",
            "sourceUrl": "https://oportunidadeslaborales.indecopi.gob.pe/convocatorias-cas/detalle-030-2026",
            "proposed": {
                "title": "Analista de Calidad de Software",
                "employer": "INDECOPI",
                "externalReference": "CAS N° 030-2026",
                "applyUrl": "https://oportunidadeslaborales.indecopi.gob.pe/postulacion/030-2026",
            },
        }

        radar_entry = record_radar_discovery(
            radar_source="laboral.pe",
            secondary_url="https://laboral.pe/oferta/qa-indecopi-colision",
            process_code="CAS N° 030-2026",
            entity="INDECOPI",
            short_title="Analista de Calidad de Software",
            official_url="https://oportunidadeslaborales.indecopi.gob.pe/convocatorias-cas/detalle-030-2026",
        )

        dup_report = check_radar_duplicates([radar_entry], inbox_candidates=[existing_candidate])
        self.assertGreater(len(dup_report["collisions"]), 0)
        self.assertEqual(dup_report["summaryByType"]["EXACT_DUPLICATE"], 1)

    # =========================================================================
    # 8. Salvaguardas de gobernanza: Autopublicación deshabilitada
    # =========================================================================

    def test_radar_sources_autopublish_disabled(self) -> None:
        """Verifica que las fuentes de radar en sources.json tengan autopublish=false y enabled=false."""
        for radar_src_id in ["postulate-pe-radar", "laboral-pe-radar"]:
            source = find_source(self.sources, radar_src_id)
            self.assertIsNotNone(source, f"Fuente {radar_src_id} debe existir en sources.json")
            self.assertFalse(source.get("enabled", True), f"{radar_src_id} debe tener enabled=False")
            self.assertFalse(source.get("autopublish", True), f"{radar_src_id} debe tener autopublish=False")
            self.assertEqual(source.get("connector"), "manual-review")

    def test_autopublish_engine_retains_unapproved_or_pending_candidates(self) -> None:
        """El motor de autopublicación debe retener fail-closed cualquier candidato de radar."""
        entry = record_radar_discovery(
            radar_source="postulate.pe",
            secondary_url="https://postulate.pe/convocatoria/test-autopub",
            process_code="CAS N° 999-2026",
            entity="SUNAT",
            short_title="Especialista Dev",
        )
        verified = verify_radar_discovery(
            entry,
            status="verified_official",
            official_url="https://unete.sunat.gob.pe/convocatoria-999",
            official_evidence={
                "title": "Especialista de Desarrollo",
                "employer": "SUNAT",
                "applyUrl": "https://unete.sunat.gob.pe/postular",
                "deadline": "2026-12-31",
            },
        )
        # Usar source_id de radar
        candidate = create_candidate_from_verified_radar(verified, source_id="postulate-pe-radar")

        # Evaluar en motor de autopublicación
        evaluation = evaluate_candidate_for_autopublication(
            candidate=candidate,
            source_registry=self.sources,
            seed_opportunities=[],
            processed_batch=[],
            as_of=date(2026, 11, 26),
        )
        # El candidato NO debe ser elegible (fail-closed por fuente no aprobada y pending_review)
        self.assertEqual(evaluation.decision, "pending_review")
        self.assertFalse(evaluation.rules["rule1_authorized_source"].passed)

    # =========================================================================
    # 9. Flujo completo mediante CLI (radar-record, radar-verify, radar-promote)
    # =========================================================================

    def test_cli_full_assisted_discovery_flow(self) -> None:
        """Verifica la ejecución de los tres subcomandos de radar en la CLI editorial."""
        # 1. radar-record
        code_rec = cli_main([
            "radar-record",
            "--source", "postulate.pe",
            "--url", "https://postulate.pe/convocatoria/especialista-devops-01",
            "--code", "CAS N° 101-2026",
            "--entity", "INDECOPI",
            "--title", "Especialista DevOps y Cloud",
            "--output", str(self.radar_file),
            "--json-report",
        ])
        self.assertEqual(code_rec, 0)
        self.assertTrue(self.radar_file.exists())

        radar_data = json.loads(self.radar_file.read_text(encoding="utf-8"))
        radar_id = radar_data["radarEntries"][0]["radarId"]

        # 2. radar-verify
        code_ver = cli_main([
            "radar-verify",
            "--input", str(self.radar_file),
            "--id", radar_id,
            "--status", "verified_official",
            "--official-url", "https://oportunidadeslaborales.indecopi.gob.pe/convocatorias-cas/detalle-101-2026",
            "--evidence-title", "Especialista en Infraestructura Cloud y DevOps",
            "--evidence-employer", "INDECOPI",
            "--evidence-apply-url", "https://oportunidadeslaborales.indecopi.gob.pe/postular/101",
            "--evidence-deadline", "2026-12-20",
            "--notes", "Verificado satisfactoriamente en portal oficial de INDECOPI.",
            "--json-report",
        ])
        self.assertEqual(code_ver, 0)

        radar_updated = json.loads(self.radar_file.read_text(encoding="utf-8"))
        self.assertEqual(radar_updated["radarEntries"][0]["verificationStatus"], "verified_official")

        # 3. radar-promote (dry-run)
        code_prom_dry = cli_main([
            "radar-promote",
            "--input", str(self.radar_file),
            "--inbox", str(self.inbox_file),
            "--source-id", "gobpe-indecopi-convocatorias",
            "--dry-run",
            "--json-report",
        ])
        self.assertEqual(code_prom_dry, 0)
        self.assertFalse(self.inbox_file.exists(), "Dry-run no debe crear el archivo de staging")

        # 4. radar-promote (apply)
        code_prom_apply = cli_main([
            "radar-promote",
            "--input", str(self.radar_file),
            "--inbox", str(self.inbox_file),
            "--source-id", "gobpe-indecopi-convocatorias",
            "--apply",
            "--json-report",
        ])
        self.assertEqual(code_prom_apply, 0)
        self.assertTrue(self.inbox_file.exists(), "Apply debe generar la bandeja de staging")

        inbox_data = json.loads(self.inbox_file.read_text(encoding="utf-8"))
        self.assertEqual(len(inbox_data["candidates"]), 1)
        candidate = inbox_data["candidates"][0]
        self.assertEqual(candidate["sourceId"], "gobpe-indecopi-convocatorias")
        self.assertEqual(candidate["proposed"]["title"], "Especialista en Infraestructura Cloud y DevOps")
        self.assertEqual(candidate["captureMethod"], "manual")
        self.assertEqual(candidate["editorialReview"]["status"], "pending_review")


if __name__ == "__main__":
    unittest.main()
