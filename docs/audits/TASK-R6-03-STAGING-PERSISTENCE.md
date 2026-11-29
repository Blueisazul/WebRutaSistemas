# AUDITORÍA TÉCNICA Y DE ARQUITECTURA: TASK-R6-03-STAGING-PERSISTENCE
## Persistencia Durable y Orquestación Desatendida de Adquisición y Autopublicación

- **Identificador de Tarea:** `TASK-R6-03-STAGING-PERSISTENCE`
- **Proyecto:** Velora (`WebRutaSistemas`)
- **Fase:** R6 — Automatización de Adquisición y Verificación
- **Prioridad:** P1 (Bloqueante evolutivo para adquisición periódica desatendida)
- **Clasificación:** `[REUTILIZACIÓN_INTERNA]` + `[REFACTOR/FIX]`
- **Fecha de Implementación y Verificación:** 29 de noviembre de 2026
- **Estado de Tarea:** `COMPLETED_VERIFIED` (Implementado, probado con 16 tests unitarios/integración dedicados y 372 pruebas de regresión en verde)

---

## 1. Resumen Ejecutivo y Diagnóstico Previo

### 1.1 El Cuello de Botella Operativo
En las fases R6-01 y R6-02 se desarrollaron e implementaron con éxito:
1. El motor determinista de autopublicación (`collector/autopublish.py`) con seis reglas objetivas y política *fail-closed*.
2. El motor de revalidación periódica (`collector/revalidation.py`) para monitorizar la vigencia del catálogo canónico.

Sin embargo, la automatización desatendida periódica de adquisición se encontraba bloqueada debido a la naturaleza efímera de los entornos de ejecución en GitHub Actions:
- `data/candidates/inbox.local.json` se encuentra ignorado por Git en el archivo `.gitignore` para evitar contaminar la rama `main` con borradores o candidatos no aptos.
- Los runners de GitHub Actions destruyen su sistema de archivos al concluir cada ejecución. El almacenamiento mediante artefactos temporales (`actions/upload-artifact`) no ofrece garantías de retención durable, historial auditable ni concurrencia transaccional.
- Sin un historial persistido de candidatos, cada ciclo desatendido incurría en descubrimiento redundante o corría el riesgo de perder candidatos retenidos temporalmente a la espera de validación de vigencia.

### 1.2 Objetivos Cumplidos
1. **Persistencia Durable Git-Native (Zero-SaaS):** Implementación de la estrategia de persistencia en rama aislada `data-staging`, desacoplada de la rama de producción `main`, sin incurrir en bases de datos externas ni servicios propietarios.
2. **Resiliencia Incremental por Fuente:** Persistencia atómica de candidatos inmediatamente tras el procesamiento exitoso de cada fuente, aislando fallos de red o errores de parseo de fuentes posteriores.
3. **Selección Dinámica de Fuentes Autorizadas:** Filtrado determinista en `collector/policy.py` que selecciona fuentes automatizadas activas e inhabilita estrictamente fuentes bajo demanda (Decisión 6: INDECOPI) o radares manuales (Decisión 7: Postulate.pe y Laboral.pe).
4. **Seguimiento Operacional de Candidatos Retenidos:** Enriquecimiento del staging con metadatos `operationalReview` (motivos estructurados de retención, conteo de reintentos, fechas de próximo reintento y transición determinista a rechazo terminal tras superar el umbral de reintentos).
5. **Workflow Periódico Desatendido:** Creación del flujo de GitHub Actions `.github/workflows/periodic-acquisition.yml` (martes y viernes a las 06:00 Lima / 11:00 UTC) con checkout condicional de staging y generación de Pull Requests únicamente cuando existan vacantes promovidas (cero PRs vacíos).

---

## 2. Arquitectura de Persistencia Durable (`data-staging`)

### 2.1 Modelo de Ramas Desacopladas
Para preservar la pureza del repositorio estático y cumplir los principios OSS-First de Velora:

```
[GitHub Repository: Blueisazul/WebRutaSistemas]
       │
       ├── branch: main (Producción / Catálogo Canónico)
       │     ├── data/opportunities.seed.json (117 vacantes canónicas)
       │     ├── data/opportunities.json (Snapshot público)
       │     └── .gitignore (ignora data/candidates/inbox.local.json localmente)
       │
       └── branch: data-staging (Orphan Branch / Estado Operativo Staging)
             ├── data/candidates/inbox.json (Bandeja histórica durable)
             └── data/candidates/staging-metadata.json (Auditoría de ejecuciones)
```

- **Aislamiento Total:** La rama `main` contiene únicamente código, configuración y oportunidades validadas canónicamente.
- **Historial Completo:** La rama `data-staging` conserva la evolución histórica del staging de candidatos, permitiendo recuperar versiones previas mediante Git sin afectar el sitio estático desplegado en GitHub Pages / Vercel.
- **Transparencia y Cero Costo:** Utiliza la infraestructura Git nativa sin recurrir a bases de datos relacionales, buckets S3 ni servicios comerciales de almacenamiento de datos.

### 2.2 Integridad y Escritura Atómica (`collector/staging_persistence.py`)

Para garantizar que ningún fallo del proceso, corte de energía o interrupción del runner corrompa el staging:

1. **Escritura Atómica (`atomic_write`):**
   - El archivo JSON se serializa primero en un archivo temporal en el mismo directorio (`tempfile.NamedTemporaryFile`).
   - Se asegura la persistencia en disco llamando a `os.fsync`.
   - Se realiza un reemplazo atómico mediante `os.replace`, garantizando que el archivo destino jamás quede en estado intermedio o truncado.
2. **Protección Contra Truncamiento Inadvertido (`Anti-Truncation Guard`):**
   - Si el archivo preexistente contenía $N$ candidatos y la nueva escritura intenta persistir menos candidatos sin la bandera explícita `allow_shrinkage=True`, se aborta la operación con `StagingCorruptionError`.
3. **Copias de Respaldo Automáticas (`Automatic Rolling Backups`):**
   - Antes de cada mutación se preserva una copia previa en `data/candidates/inbox.local.json.bak`.
   - Ante cualquier falla de deserialización en tiempo de lectura, se dispone de la función `recover_staging_from_backup`.
4. **Control de Concurrencia Exclusiva (`staging_lock`):**
   - Se implementa un mecanismo de exclusión mutua basado en archivo testigo `staging.lock` (`O_CREAT | O_EXCL`).
   - Cuenta con detección y purga automática de bloqueos huérfanos (*stale locks*) si el proceso anterior feneció abruptamente tras superar el tiempo de gracia (por defecto 1800 segundos).

---

## 3. Componentes Implementados y Modificados

### 3.1 `collector/staging_persistence.py` *(Nuevo)*
Módulo centralizado de acceso a datos de staging:
- `load_staging_inbox(path)`: Carga validada con tolerancia a archivo inexistente (retorna estructura vacía conforme a Schema Version 1).
- `validate_staging_payload(payload)`: Comprobación estructural estricta de esquemas y lista de candidatos.
- `save_staging_inbox(path, payload, ...)`: Escritura atómica, copias de seguridad y verificación de no-regresión cuantitativa.
- `staging_lock(lock_path, timeout, stale_after)`: Context manager para sincronización y exclusión mutua.
- `load_staging_metadata(path)` / `save_staging_metadata(path, meta)`: Registro de telemetría de ejecuciones por fuente.

### 3.2 `collector/policy.py` *(Modificado)*
Incorporación de la lógica de autorización de fuentes periódicas desatendidas:
- `is_periodic_acquisition_eligible(source_id, registry)`: Evalúa deterministamente si una fuente está autorizada (`authorized: true`), activa (`status: active`), tiene conector de captura automatizada (`captureMethod: automated`) y modo de operación desatendido.
- **Exclusiones Estrictas Garantizadas:**
  - `gobpe-indecopi-convocatorias`: Excluida en virtud de la **Decisión 6** del Propietario (modo `on_demand`).
  - `postulate-pe-radar` y `laboral-pe-radar`: Excluidas en virtud de la **Decisión 7** (función de radar secundario manual).
  - Fuentes de ATS comerciales no habilitadas (`greenhouse`, etc.).
- `get_periodic_sources(registry)`: Retorna la lista oficial de las 9 fuentes periódicas autorizadas (Lever Fintual, Lever Kavak, Ositrán, Defensoría del Pueblo, UTP HiringRoom, Stefanini HiringRoom, Canvia HiringRoom, MyApps HiringRoom, Efitec HiringRoom).

### 3.3 `collector/sources.json` *(Modificado)*
- Se explicitó la propiedad `"operationMode": "on_demand"` en la fuente `gobpe-indecopi-convocatorias` para ratificar contractualmente el cumplimiento de la Decisión 6.

### 3.4 `collector/acquisition_runner.py` *(Modificado)*
- Integración de `load_staging_inbox` y `save_staging_inbox` con soporte incremental (`incremental=True`).
- Adquisición por lotes aislados: Tras procesar cada fuente, se persisten inmediatamente los candidatos acumulados en el staging. Si una fuente ulterior falla, los candidatos de las fuentes previas quedan salvaguardados en disco.
- Incorporación del parámetro `periodic_only=True` para aplicar de forma transparente la política de filtrado desatendido.

### 3.5 `collector/autopublish.py` *(Modificado)*
- Integración de la persistencia atómica en la bandeja de staging.
- Implementación del ciclo de vida de candidatos retenidos (`operationalReview`):
  - **Fallas Temporales vs. Definitivas:** Se discrimina si la falta de elegibilidad se debe a evidencia transitoria de vigencia o inconsistencias remediables, asignando fecha de próximo reintento (`nextRetryDate`) calculada dinámicamente.
  - **Límite de Reintentos:** Se incrementa `retryCount`. Al alcanzar el umbral de 5 reintentos consecutivos sin subsanación, el candidato muta deterministamente a estado terminal (`isTerminal: true`, `editorialReview.status: "rejected"` y motivo `"Candidato descartado de forma definitiva tras superar el límite de reintentos"`).

### 3.6 `collector/periodic_orchestrator.py` *(Nuevo)*
Orquestador maestro del ciclo desatendido completo en 10 etapas:
1. Adquisición del bloqueo de concurrencia `staging.lock`.
2. Selección de fuentes autorizadas elegibles vía `collector/policy.py`.
3. Adquisición incremental con captura, normalización y deduplicación.
4. Evaluación automática de las 6 reglas de autopublicación determinista.
5. Promoción atómica al catálogo canónico (`opportunities.seed.json`) y snapshot (`opportunities.json`).
6. Enriquecimiento y persistencia de candidatos retenidos con `operationalReview`.
7. Registro de metadatos de ejecución en `staging-metadata.json`.
8. Liberación del bloqueo de concurrencia.
9. Evaluación de elegibilidad para Pull Request (`pr_eligible: true` únicamente si `total_promoted_canonical > 0`).
10. Generación del reporte consolidado `PeriodicCycleReport` (disponible en texto y JSON).

### 3.7 `scripts/editorial_cli.py` *(Modificado)*
- Incorporación del comando `periodic-cycle` en la CLI editorial:
  ```bash
  python scripts/editorial_cli.py periodic-cycle --apply --fixtures-dir tests/fixtures/ats
  ```
- Soporta banderas `--apply`, `--dry-run`, `--inbox`, `--seed`, `--snapshot`, `--metadata`, `--fixtures-dir`, `--source`, `--as-of`, `--max-promote`, `--output-report` y `--json-report`.

### 3.8 `.github/workflows/periodic-acquisition.yml` *(Nuevo)*
Workflow desatendido de GitHub Actions:
- **Cron:** `"0 11 * * 2,5"` (Martes y Viernes a las 11:00 UTC / 06:00 hora de Lima).
- **Desencadenador Manual:** `workflow_dispatch` con parámetros parametrizables (`dry_run`, `source_override`, `max_promote`).
- **Permisos Mínimos:** `contents: write`, `pull-requests: write`.
- **Concurrencia:** `group: periodic-acquisition`, `cancel-in-progress: false` para evitar colisiones.
- **Paso 1: Staging Checkout:** Clona la rama `data-staging` en un subdirectorio temporal o inicializa una huella vacía si no existe.
- **Paso 2: Ejecución del Orquestador:** Corre `editorial_cli.py periodic-cycle --apply`.
- **Paso 3: Persistencia de Staging:** Realiza commit y push del inbox actualizado a la rama `data-staging`.
- **Paso 4: Packaging de PR hacia Main:** Si y sólo si se promovieron oportunidades canónicas, crea una rama temporal `integration/autopublish-<run_id>` y abre un Pull Request contra `main` utilizando `gh pr create` con el resumen estructurado de las vacantes añadidas.

---

## 4. Evidencias de Pruebas y Verificación

### 4.1 Pruebas Unitarias de Persistencia Staging (`tests/test_staging_persistence.py`)
10 escenarios exhaustivos evaluados con éxito:
1. `test_load_non_existent_returns_empty_schema_payload`: Tolerancia a ausencia de archivo.
2. `test_load_valid_inbox`: Carga y tipado estricto.
3. `test_load_empty_file_raises_corruption_error`: Detección de archivo vacío / truncado.
4. `test_load_corrupted_json_raises_corruption_error`: Rechazo de sintaxis JSON inválida.
5. `test_save_atomic_and_read_back`: Verificación de escritura atómica y consistencia.
6. `test_anti_truncation_guard_prevents_accidental_candidate_loss`: Prevención de pérdida accidental de candidatos.
7. `test_backup_creation_and_recovery`: Creación y restauración de copias de seguridad `.bak`.
8. `test_staging_lock_prevents_concurrent_runs`: Exclusión mutua ante colisión de procesos.
9. `test_staging_lock_cleans_stale_lock`: Recuperación automática de bloqueos caducados.
10. `test_metadata_persistence`: Persistencia y lectura de metadatos de sincronización.

### 4.2 Pruebas de Integración de Orquestación (`tests/test_periodic_orchestration_r6_03.py`)
6 escenarios de integración extremo a extremo evaluados con éxito:
1. `test_policy_source_filtering_strictly_excludes_unauthorized_and_on_demand`: Comprobación de que fuentes bajo demanda (INDECOPI) y radares son excluidos al 100%.
2. `test_incremental_persistence_retains_prior_source_when_later_source_fails`: Verificación de que la falla forzada de una fuente no descarta los candidatos adquiridos de la fuente precedente.
3. `test_idempotence_second_run_produces_zero_duplicate_candidates`: Ejecución sucesiva del ciclo comprobando 0 candidatos duplicados generados.
4. `test_retained_candidate_operational_review_tracking_and_retry_limits`: Verificación del ciclo de vida de candidatos retenidos, conteo de reintentos y transición a rechazo terminal al reintento 5.
5. `test_pull_request_metadata_packaging_avoids_empty_prs`: Comprobación de que sin vacantes promovidas no se genera Pull Request.
6. `test_workflow_yaml_structure_and_constraints`: Validación sintáctica y estructural de `.github/workflows/periodic-acquisition.yml`.

### 4.3 Resultados de Regresión y Validación Canónica
- **Suite Completa Pytest:** `372 passed in 9.14s` (100% pruebas de repositorio en verde).
- **Validador Canónico (`scripts/validate_catalog.py`):** `Válido: 117 fichas; modo=publicación no vacía; fecha Lima=2026-11-29`.
- **Contratos UI y Degradación (`tests/catalog_ui.test.cjs`):** `OK: public catalog filtering scenarios passed. OK: root/Pages paths and failed-catalog degradation scenarios passed.`

---

## 5. Matriz de Decisiones y Exclusiones de Fuentes

| Fuente | ID | Modo de Operación | Estado en Adquisición Periódica | Fundamento / Decisión |
|---|---|---|---|---|
| **INDECOPI Convocatorias** | `gobpe-indecopi-convocatorias` | Bajo demanda (`on_demand`) | **EXCLUIDA** | **Decisión 6:** Operación bajo demanda expresamente ratificada por el propietario. |
| **Postulate.pe** | `postulate-pe-radar` | Radar manual | **EXCLUIDA** | **Decisión 7:** Radar secundario manual; sin extracción automatizada autorizada. |
| **Laboral.pe** | `laboral-pe-radar` | Retirada / Radar manual | **EXCLUIDA** | **Decisión 7:** Retirada por inestabilidad de enlaces y falta de autorización de reemisión. |
| **Greenhouse ATS** | `greenhouse-sandbox` | En desarrollo | **EXCLUIDA** | Conector no liberado para producción desatendida. |
| **Lever Fintual** | `lever-fintual` | Periódico desatendido | **HABILITADA** | Fuente autorizada con API JSON pública y conector operativo. |
| **Lever Kavak** | `lever-kavak` | Periódico desatendido | **HABILITADA** | Fuente autorizada con API JSON pública y conector operativo. |
| **Ositrán Convocatorias** | `ositran-convocatorias` | Periódico desatendido | **HABILITADA** | Portal público oficial del Estado con conector validado. |
| **Defensoría del Pueblo** | `defensoria-del-pueblo-cas` | Periódico desatendido | **HABILITADA** | Portal público oficial CAS con conector validado. |
| **UTP HiringRoom** | `utp-hiringroom-campus` | Periódico desatendido | **HABILITADA** | Portal de empleo universitario con conector HiringRoom. |
| **Stefanini HiringRoom** | `stefanini-hiringroom` | Periódico desatendido | **HABILITADA** | Empresa de TI autorizada con conector HiringRoom. |
| **Canvia HiringRoom** | `canvia-hiringroom` | Periódico desatendido | **HABILITADA** | Empresa de TI autorizada con conector HiringRoom. |
| **MyApps HiringRoom** | `myapps-hiringroom` | Periódico desatendido | **HABILITADA** | Empresa de TI autorizada con conector HiringRoom. |
| **Efitec HiringRoom** | `efitec-hiringroom` | Periódico desatendido | **HABILITADA** | Empresa de TI autorizada con conector HiringRoom. |

---

## 6. Procedimiento Operativo para Activación Remota

Dado el compromiso de no realizar push ni mutaciones directas a ramas remotas durante la auditoría, la activación de la rama `data-staging` en GitHub requiere autorización explícita del propietario.

### 6.1 Procedimiento Aislado Seguro (Recomendado)
Para evitar cualquier riesgo sobre el espacio de trabajo local (evitando terminantemente comandos destructivos como `git rm -rf .` o `git clean -fdx` en el árbol de trabajo actual), se dispone del script automatizado en aislamiento:

```bash
# 1. Simulación y verificación en aislamiento temporal (dry-run por defecto)
python scripts/init_data_staging_isolated.py

# 2. Publicación de la rama remota tras autorización del propietario
python scripts/init_data_staging_isolated.py --apply
```

Este procedimiento opera exclusivamente dentro de un directorio temporal (`tempfile`), inicializa el repositorio con la estructura canónica Schema 1 (`data/candidates/inbox.json` y `data/candidates/staging-metadata.json`) y publica directamente la referencia remota sin tocar ningún archivo ni rama del árbol de trabajo principal.

### 6.2 Procedimiento Manual Equivalente en Directorio Temporal
Si se desea realizar la operación manualmente sin herramientas intermedias:

```bash
# 1. Crear directorio temporal completamente aislado
TMP_INIT=$(mktemp -d 2>/dev/null || mktemp -d -t 'velora_staging')

# 2. Inicializar repositorio Git en el directorio temporal
git -C "$TMP_INIT" init -b data-staging
git -C "$TMP_INIT" remote add origin "$(git remote get-url origin)"

# 3. Crear estructura de staging en el directorio temporal
mkdir -p "$TMP_INIT/data/candidates"
cat << 'EOF' > "$TMP_INIT/data/candidates/inbox.json"
{
  "schemaVersion": 1,
  "candidates": []
}
EOF

cat << 'EOF' > "$TMP_INIT/data/candidates/staging-metadata.json"
{
  "schemaVersion": 1,
  "lastCycle": null,
  "sources": {}
}
EOF

# 4. Crear commit en el directorio temporal
git -C "$TMP_INIT" config user.name "Blueisazul"
git -C "$TMP_INIT" config user.email "N00214419@upn.pe"
git -C "$TMP_INIT" add -f data/candidates/inbox.json data/candidates/staging-metadata.json
git -C "$TMP_INIT" commit -m "chore(staging): initialize durable staging persistence branch [skip ci]"

# 5. Publicar en origen remoto (CON AUTORIZACIÓN DEL PROPIETARIO)
git -C "$TMP_INIT" push origin data-staging

# 6. Limpiar directorio temporal
rm -rf "$TMP_INIT"
```

Una vez que la rama `data-staging` exista en el origen remoto, el workflow `.github/workflows/periodic-acquisition.yml` operará de forma 100% desatendida conforme al cron programado.
