"""Módulo de descubrimiento asistido de fuentes secundarias para Velora (TASK-R5-04-02).

Implementa el piloto de radar de descubrimiento asistido para:
- https://postulate.pe/
- https://laboral.pe/

Garantías de diseño:
1. Las fuentes secundarias operan EXCLUSIVAMENTE como radares para identificar convocatorias.
2. La fuente oficial primaria de la entidad convocante es la ÚNICA referencia válida para verificar datos.
3. Solo se capturan metadatos estrictamente permitidos (código de proceso, entidad, título breve, URLs, fechas).
4. Prohibición estricta de almacenar descripciones completas, requisitos o textos de los portales secundarios.
5. Separación absoluta entre datos no verificados de radar y datos verificados en la fuente oficial.
6. Ningún candidato descubierto ingresa directamente al catálogo público ni activa reglas de autopublicación.
7. Cero dependencias externas (utiliza la biblioteca estándar de Python).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .ats_connectors import _is_valid_https_url
from .dedup import deduplicate_candidates, EXACT_DUPLICATE, IDENTIFIER_COLLISION, POSSIBLE_DUPLICATE

LIMA_TIMEZONE = timezone(timedelta(hours=-5))

# Fuentes secundarias autorizadas para el piloto
AUTHORIZED_RADAR_SOURCES = {
    "postulate.pe": {
        "source_id": "postulate-pe-radar",
        "name": "Postulate.pe",
        "allowed_hosts": {"postulate.pe", "www.postulate.pe"},
    },
    "laboral.pe": {
        "source_id": "laboral-pe-radar",
        "name": "Laboral.pe",
        "allowed_hosts": {"laboral.pe", "www.laboral.pe"},
    },
}

# Campos permitidos en el registro de radar
PERMITTED_RADAR_FIELDS = {
    "radarId",
    "radarSource",
    "secondaryUrl",
    "processCode",
    "entity",
    "shortTitle",
    "officialUrl",
    "detectedAt",
    "verifiedAt",
    "verificationStatus",
    "verificationNotes",
    "officialEvidence",
}

# Campos prohibidos expresamente (para evitar extracción de contenidos secundarios)
PROHIBITED_RADAR_FIELDS = {
    "description",
    "fullDescription",
    "requirementsText",
    "basesText",
    "content",
    "rawHtml",
    "bodyText",
    "editorialSummary",
    "images",
}

# Estados válidos de verificación de radar
VERIFICATION_STATUSES = {
    "unverified",           # Detectado en radar secundario; pendiente de verificación oficial
    "verified_official",     # Verificado y confirmado directamente en la fuente oficial primaria
    "rejected_unreachable",  # La fuente oficial primaria es inaccesible o retorna error HTTP
    "rejected_expired",      # Proceso ya vencido o concluido en la fuente oficial primaria
    "rejected_not_found",    # Proceso inexistente en el portal de la entidad convocante
    "rejected_out_of_scope", # Oportunidad no afín a Sistemas, TI o alcance de Velora
}

# Límites estrictos de longitud para evitar almacenamiento encubierto de descripciones
MAX_SHORT_TITLE_LENGTH = 150
MAX_ENTITY_LENGTH = 120
MAX_PROCESS_CODE_LENGTH = 80
MAX_NOTES_LENGTH = 500


def current_lima_timestamp() -> str:
    """Retorna la marca temporal actual con huso horario America/Lima (UTC-5)."""
    return datetime.now(LIMA_TIMEZONE).isoformat(timespec="seconds")


def generate_radar_id(radar_source: str, secondary_url: str) -> str:
    """Genera un identificador determinista y reproducible para un registro de radar."""
    hash_digest = hashlib.sha256(f"{radar_source}:{secondary_url.strip().lower()}".encode("utf-8")).hexdigest()[:12]
    source_prefix = "POSTULATE" if "postulate" in radar_source else "LABORAL"
    return f"RADAR-{source_prefix}-{hash_digest.upper()}"


def validate_radar_entry(entry: dict) -> tuple[bool, list[str]]:
    """Valida que una entrada de radar cumpla estrictamente todas las restricciones del piloto.

    Retorna (es_valido, lista_de_errores).
    """
    errors: list[str] = []

    if not isinstance(entry, dict):
        return False, ["La entrada de radar debe ser un diccionario JSON"]

    # 1. Verificación de campos prohibidos
    prohibited_found = set(entry.keys()) & PROHIBITED_RADAR_FIELDS
    if prohibited_found:
        errors.append(
            f"Violación de restricciones: se detectaron campos de contenido no permitidos ({', '.join(sorted(prohibited_found))}). "
            "Está estrictamente prohibido copiar descripciones, requisitos o bases de portales secundarios."
        )

    # 2. Verificación de campos desconocidos
    extra_fields = set(entry.keys()) - PERMITTED_RADAR_FIELDS
    if extra_fields:
        errors.append(f"Campos no permitidos en el registro de radar: {', '.join(sorted(extra_fields))}")

    # 3. Verificación de fuente secundaria
    radar_source = entry.get("radarSource")
    if not radar_source or radar_source not in AUTHORIZED_RADAR_SOURCES:
        errors.append(
            f"Fuente secundaria '{radar_source}' no autorizada. El piloto se limita estrictamente a: "
            f"{', '.join(sorted(AUTHORIZED_RADAR_SOURCES.keys()))}"
        )

    # 4. Verificación de URL secundaria
    secondary_url = entry.get("secondaryUrl")
    sec_ok, sec_host = _is_valid_https_url(secondary_url)
    if not sec_ok:
        errors.append("secondaryUrl debe ser una URL HTTPS válida")
    elif radar_source in AUTHORIZED_RADAR_SOURCES:
        allowed = AUTHORIZED_RADAR_SOURCES[radar_source]["allowed_hosts"]
        if sec_host not in allowed:
            errors.append(f"El host de secondaryUrl '{sec_host}' no corresponde a los hosts permitidos para {radar_source}: {allowed}")

    # 5. Verificación de límites de texto permitidos
    short_title = entry.get("shortTitle")
    if short_title is not None:
        if not isinstance(short_title, str):
            errors.append("shortTitle debe ser una cadena de texto o null")
        elif len(short_title) > MAX_SHORT_TITLE_LENGTH:
            errors.append(f"shortTitle excede el límite de {MAX_SHORT_TITLE_LENGTH} caracteres (longitud={len(short_title)})")

    entity = entry.get("entity")
    if entity is not None:
        if not isinstance(entity, str):
            errors.append("entity debe ser una cadena de texto o null")
        elif len(entity) > MAX_ENTITY_LENGTH:
            errors.append(f"entity excede el límite de {MAX_ENTITY_LENGTH} caracteres (longitud={len(entity)})")

    process_code = entry.get("processCode")
    if process_code is not None:
        if not isinstance(process_code, str):
            errors.append("processCode debe ser una cadena de texto o null")
        elif len(process_code) > MAX_PROCESS_CODE_LENGTH:
            errors.append(f"processCode excede el límite de {MAX_PROCESS_CODE_LENGTH} caracteres (longitud={len(process_code)})")

    notes = entry.get("verificationNotes")
    if notes is not None and len(str(notes)) > MAX_NOTES_LENGTH:
        errors.append(f"verificationNotes excede el límite de {MAX_NOTES_LENGTH} caracteres")

    # 6. Verificación de estado
    status = entry.get("verificationStatus")
    if status not in VERIFICATION_STATUSES:
        errors.append(f"verificationStatus '{status}' inválido. Estados permitidos: {', '.join(sorted(VERIFICATION_STATUSES))}")

    # 7. Reglas de integridad de verificación
    official_url = entry.get("officialUrl")
    if official_url is not None:
        off_ok, _ = _is_valid_https_url(official_url)
        if not off_ok:
            errors.append("officialUrl debe ser una URL HTTPS válida")
        elif secondary_url and official_url.strip().casefold() == secondary_url.strip().casefold():
            errors.append("officialUrl no puede ser idéntica a secondaryUrl; debe apuntar a la fuente oficial de la entidad")

    if status == "verified_official":
        if not official_url:
            errors.append("Un candidato no puede considerarse 'verified_official' sin una URL oficial primaria (officialUrl)")
        if not entry.get("verifiedAt"):
            errors.append("Un candidato verificado requiere registrar la fecha de comprobación (verifiedAt)")
        evidence = entry.get("officialEvidence")
        if not isinstance(evidence, dict) or not evidence:
            errors.append("Un candidato verificado requiere registrar la evidencia observada en la fuente oficial (officialEvidence)")
        elif not evidence.get("title") or not evidence.get("employer") or not evidence.get("applyUrl"):
            errors.append("La evidencia oficial debe confirmar como mínimo: title, employer y applyUrl")

    # 8. Verificación de fechas
    detected_at = entry.get("detectedAt")
    if not detected_at:
        errors.append("detectedAt es obligatorio")

    return (len(errors) == 0, errors)


def record_radar_discovery(
    *,
    radar_source: str,
    secondary_url: str,
    process_code: str | None = None,
    entity: str | None = None,
    short_title: str | None = None,
    official_url: str | None = None,
    detected_at: str | None = None,
    notes: str | None = None,
) -> dict:
    """Crea un registro de radar de descubrimiento asistido en estado 'unverified'.

    Captura únicamente los metadatos de referencia permitidos sin contenido editorial.
    """
    clean_source = radar_source.strip().lower()
    clean_sec_url = secondary_url.strip()
    timestamp = detected_at or current_lima_timestamp()
    radar_id = generate_radar_id(clean_source, clean_sec_url)

    entry = {
        "radarId": radar_id,
        "radarSource": clean_source,
        "secondaryUrl": clean_sec_url,
        "processCode": process_code.strip() if process_code else None,
        "entity": entity.strip() if entity else None,
        "shortTitle": short_title.strip() if short_title else None,
        "officialUrl": official_url.strip() if official_url else None,
        "detectedAt": timestamp,
        "verifiedAt": None,
        "verificationStatus": "unverified",
        "verificationNotes": notes.strip() if notes else None,
        "officialEvidence": None,
    }

    is_valid, errors = validate_radar_entry(entry)
    if not is_valid:
        raise ValueError(f"Registro de radar inválido: {'; '.join(errors)}")

    return entry


def verify_radar_discovery(
    entry: dict,
    *,
    status: str,
    official_url: str,
    verified_at: str | None = None,
    notes: str | None = None,
    official_evidence: dict | None = None,
) -> dict:
    """Actualiza una entrada de radar con el resultado de la verificación en la fuente primaria oficial."""
    updated = dict(entry)
    timestamp = verified_at or current_lima_timestamp()

    updated["verificationStatus"] = status
    updated["officialUrl"] = official_url.strip() if official_url else None
    updated["verifiedAt"] = timestamp
    if notes:
        updated["verificationNotes"] = notes.strip()
    if official_evidence:
        updated["officialEvidence"] = dict(official_evidence)

    is_valid, errors = validate_radar_entry(updated)
    if not is_valid:
        raise ValueError(f"Actualización de verificación inválida: {'; '.join(errors)}")

    return updated


def create_candidate_from_verified_radar(
    entry: dict,
    *,
    source_id: str = "gobpe-indecopi-convocatorias",
    candidate_id: str | None = None,
) -> dict:
    """Convierte un registro de radar verificado en la fuente primaria en una ficha Candidate Schema 2.

    Condición obligatoria: la entrada debe tener verificationStatus='verified_official'
    y evidencia completa observada directamente en la fuente oficial primaria.
    """
    is_valid, errors = validate_radar_entry(entry)
    if not is_valid:
        raise ValueError(f"No se puede generar candidato desde una entrada de radar inválida: {'; '.join(errors)}")

    if entry.get("verificationStatus") != "verified_official":
        raise ValueError(
            f"Solo se pueden promover candidatos con estado 'verified_official'. Estado actual: '{entry.get('verificationStatus')}'. "
            "Está prohibido incorporar oportunidades a staging basándose únicamente en fuentes secundarias no confirmadas."
        )

    evidence = entry.get("officialEvidence", {})
    official_url = entry.get("officialUrl")
    verified_at = entry.get("verifiedAt")

    # Identificador determinista basado en la fuente oficial primaria
    if not candidate_id:
        source_hash = hashlib.sha256(f"{source_id}:{official_url}".encode("utf-8")).hexdigest()[:12]
        candidate_id = f"CAND-PE-{source_hash.upper()}"

    # Construcción de proposed fields desde la evidencia observada en la fuente oficial primaria
    proposed = {
        "title": evidence.get("title"),
        "employer": evidence.get("employer"),
        "publisher": evidence.get("publisher", evidence.get("employer")),
        "externalReference": entry.get("processCode"),
        "applyUrl": evidence.get("applyUrl", official_url),
        "publishedAt": evidence.get("publishedAt"),
        "deadline": evidence.get("deadline"),
        "location": evidence.get("location", "Perú"),
        "mode": evidence.get("mode", "Presencial"),
        "opportunityType": evidence.get("opportunityType", "Empleo"),
        "salary": evidence.get("salary"),
        "benefits": evidence.get("benefits"),
        "requirements": evidence.get("requirements"),
        "contractType": evidence.get("contractType"),
        "laborRegime": evidence.get("laborRegime"),
        "laborRegimeCertainty": evidence.get("laborRegimeCertainty", "explicit_in_source" if evidence.get("laborRegime") else None),
    }

    # Field evidence apunta SIEMPRE a la fuente oficial primaria
    field_evidence = []
    for field_name, value in proposed.items():
        if value not in (None, ""):
            evidence_url = proposed.get("applyUrl") if field_name == "applyUrl" and proposed.get("applyUrl") else official_url
            field_evidence.append({
                "field": field_name,
                "url": evidence_url,
                "observedAt": verified_at,
            })

    candidate_record = {
        "candidateId": candidate_id,
        "sourceId": source_id,
        "sourceUrl": official_url,
        "capturedAt": verified_at,
        "captureMethod": "manual",
        "proposed": proposed,
        "fieldEvidence": field_evidence,
        "editorialReview": {
            "status": "pending_review",
            "reviewer": None,
            "reviewedAt": None,
            "decisionNote": (
                f"Descubierto mediante radar asistido en {entry.get('radarSource')} ({entry.get('secondaryUrl')}). "
                f"Verificado directamente en fuente oficial ({official_url}) el {verified_at}."
            ),
        },
    }

    return candidate_record


def check_radar_duplicates(
    radar_entries: list[dict],
    *,
    inbox_candidates: list[dict] | None = None,
    seed_opportunities: list[dict] | None = None,
) -> dict:
    """Evalúa colisiones o duplicados de entradas de radar frente a la bandeja y al catálogo canónico."""
    # Convertir entradas que tengan officialUrl en candidatos simulados para evaluar colisiones
    simulated_candidates = []
    for r in radar_entries:
        if r.get("officialUrl"):
            evidence = r.get("officialEvidence") or {}
            sim_cand = {
                "candidateId": r.get("radarId"),
                "sourceId": r.get("radarSource") or "radar",
                "sourceUrl": r.get("officialUrl"),
                "proposed": {
                    "title": evidence.get("title") or r.get("shortTitle"),
                    "employer": evidence.get("employer") or r.get("entity"),
                    "externalReference": r.get("processCode"),
                    "applyUrl": evidence.get("applyUrl") or r.get("officialUrl"),
                    "location": evidence.get("location") or "Perú",
                    "mode": evidence.get("mode") or "Presencial",
                    "opportunityType": evidence.get("opportunityType") or "Empleo",
                },
            }
            simulated_candidates.append(sim_cand)

    report = deduplicate_candidates(
        simulated_candidates,
        inbox_candidates=inbox_candidates or [],
        seed_opportunities=seed_opportunities or [],
    )
    return report.to_dict()
