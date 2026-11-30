# INFORME DE VALIDACIÓN OPERATIVA: TASK-R6-03-OPS-VALIDATION
## Certificación Operativa de Adquisición Periódica y Primera Ejecución Desatendida de Velora

- **Identificador de Tarea:** `TASK-R6-03-OPS-VALIDATION`
- **Proyecto:** Velora (`Blueisazul/WebRutaSistemas`)
- **Fase:** R6 — Automatización de Adquisición y Verificación (`R6.5`)
- **Prioridad:** P1 — Validación operativa de automatización
- **Fecha de Auditoría:** 29 de noviembre de 2026
- **Estado de la Tarea:** **`COMPLETED_WITH_LIMITATIONS`**
- **Dictamen de Entrega:** **`COMPLETED_WITH_LIMITATIONS`** (Corrección publicada en `origin/main` commit `fb47a1850d3c127ee90a871588343469f3b43255`; workflow validado remotamente en dry-run exitoso [Run ID `46354384927`]; primera ejecución programada real del martes 1 de diciembre de 2026 pendiente de observación y certificación operacional final).
- **Clasificación:** `[REFACTOR/FIX]` + `[AUDITORÍA_TÉCNICA]` + `[REUTILIZACIÓN_INTERNA]`
- **Merge Commit previo de R6-03 en `main`:** `197696a45b0ed71d3c4dfdd2c3189d3e2d25f5a6`
- **Commit de Corrección Publicado en `origin/main`:** `fb47a1850d3c127ee90a871588343469f3b43255`
- **HEAD Remoto de `origin/main`:** `fb47a1850d3c127ee90a871588343469f3b43255`
- **HEAD Remoto de `origin/data-staging`:** `aff0f47a89b3c728bb593e86b249a5265b780243`
- **Workflow Auditado, Corregido y Validado:** `.github/workflows/periodic-acquisition.yml` (ID: `434953656`)
- **Validación Remota en Dry-Run:** Run ID `46354384927` (https://github.com/Blueisazul/WebRutaSistemas/actions/runs/46354384927)

---

## 1. Resumen Ejecutivo y Diagnóstico Confirmado

En el marco de la certificación operativa de la fase R6, se realizó una auditoría técnica en vivo del estado de integración de `main`, de la rama remota `data-staging` y del comportamiento de GitHub Actions tras la fusión del Pull Request #3.

### 1.1 Estado Inicial y Causa Raíz
1. **Integración en `main`:** `origin/main` contiene de forma verificable el merge commit `197696a45b0ed71d3c4dfdd2c3189d3e2d25f5a6`.
2. **Defecto de Configuración Identificado:**
   - Se inspeccionaron las dos ejecuciones iniciales del workflow en `push` (`46307386315` y `46307495321`), constatando que finalizaron en `failure` con 0 jobs creados.
   - **Causa Raíz:** En `.github/workflows/periodic-acquisition.yml`, las líneas 111-117 (el bloque inline de Python que valida `INPUT_SOURCE`) fueron insertadas en la columna 1 sin sangría dentro de la directiva escalar `run: |`. De acuerdo con la especificación YAML, las líneas desindentadas rompen el bloque escalar, provocando un error sintáctico (`yaml.scanner.ScannerError: while scanning a simple key, could not find expected ':'`).
   - **Impacto Operativo:** Debido al fallo de parseo sintáctico en GitHub Actions, la API rechazaba el evento manual `workflow_dispatch` con error HTTP 422 (*"Workflow does not have 'workflow_dispatch' trigger"*) y el planificador no podía programar la ejecución desatendida del martes 1 de diciembre de 2026.

### 1.2 Corrección Local Implementada
- Se compactó la rutina de validación de `INPUT_SOURCE` en una sola línea segura de Python respetando la sangría del bloque `run: |`.
- La corrección fue validada exhaustivamente mediante PyYAML, comprobando el reconocimiento del nombre del workflow, los disparadores `['schedule', 'workflow_dispatch']`, la expresión cron `['0 11 * * 2,5']` y los inputs de dispatch `['dry_run', 'source', 'as_of']`.
- Se ejecutaron las suites de pruebas completas: 16/16 pruebas de R6-03 aprobadas y 372/372 pruebas globales aprobadas al 100%.

---

## 2. Tabla de Ejecuciones Inspeccionadas en GitHub Actions

| Run ID | Workflow | Evento | Fecha y Hora (UTC) | Commit | Estado | Conclusión | Diagnóstico Operativo |
|---|---|---|---|---|---|---|---|
| **46354384927** | `periodic-acquisition.yml` | `workflow_dispatch` | 2026-11-30 04:37:04 | `fb47a18` | `completed` | `success` | **Validación remota dry_run=true exitosa (1m 23s).** Workflow reconocido como `Unattended Periodic Acquisition & Autopublication (TASK-R6-03)`. 9 fuentes evaluadas (356 capturados, 32 filtrados, 0 promovidos, 10 retenidos en staging). Cero mutaciones en staging (paso omitido), cero mutaciones en catálogo canónico (paso omitido), artefacto subido (ID 15346749851). |
| **46307495321** | `periodic-acquisition.yml` | `push` | 2026-11-29 20:36:52 | `197696a` | `completed` | `failure` | **Error sintáctico de parseo YAML (0 jobs).** Ocurrió inmediatamente al completarse el merge a `main`. |
| **46307386315** | `periodic-acquisition.yml` | `push` | 2026-11-29 20:35:41 | `76e578b` | `completed` | `failure` | **Error sintáctico de parseo YAML (0 jobs).** Ocurrió al recibir el commit de hardening en la rama del PR. |
| **46307496615** | `refresh-catalog.yml` | `push` | 2026-11-29 20:36:52 | `197696a` | `completed` | `failure` | Fallo en Playwright `Exercise browser flows` por aserción histórica de Greenhouse expirado. **El paso de despliegue a Pages fue omitido (cero mutaciones en producción).** |
| **46303145842** | `acquisition-audit.yml` | `schedule` | 2026-11-29 19:48:15 | `d008f31` | `completed` | `success` | Auditoría periódica R4-04 ejecutada con éxito. |
| **46290214929** | `revalidation-audit.yml` | `schedule` | 2026-11-29 18:00:22 | `d008f31` | `completed` | `failure` | Auditoría de revalidación R6-02 programada. |

---

## 3. Detalle de la Corrección Aplicada en `.github/workflows/periodic-acquisition.yml`

### 3.1 Bloque Anterior Defectuoso (Líneas 109–121)
```yaml
          # 2. Validate INPUT_SOURCE if provided (must match authorized source IDs in registry)
          if [ -n "$INPUT_SOURCE" ]; then
            if ! python -c "
import json, sys
src = sys.argv[1]
with open('collector/sources.json', 'r', encoding='utf-8') as f:
    reg = json.load(f)
valid_ids = {s['id'] for s in reg.get('sources', [])}
if src not in valid_ids:
    sys.exit(1)
" "$INPUT_SOURCE"; then
              echo "ERROR DE SEGURIDAD/VALIDACIÓN: Parámetro source no autorizado o no reconocido: '$INPUT_SOURCE'" >&2
              exit 1
            fi
          fi
```

### 3.2 Bloque Corregido (Sintaxis YAML Válida al 100%)
```yaml
          # 2. Validate INPUT_SOURCE if provided (must match authorized source IDs in registry)
          if [ -n "$INPUT_SOURCE" ]; then
            if ! python -c "import json, sys; reg = json.load(open('collector/sources.json', 'r', encoding='utf-8')); sys.exit(0 if sys.argv[1] in {s['id'] for s in reg.get('sources', [])} else 1)" "$INPUT_SOURCE"; then
              echo "ERROR DE SEGURIDAD/VALIDACIÓN: Parámetro source no autorizado o no reconocido: '$INPUT_SOURCE'" >&2
              exit 1
            fi
          fi
```

---

## 4. Verificaciones de Sintaxis, Estructura y Seguridad

### 4.1 Parser PyYAML
El archivo completo `.github/workflows/periodic-acquisition.yml` fue validado mediante `yaml.safe_load`:
- **Estado del Parser:** `SUCCESS: PyYAML parsed fixed workflow successfully!`
- **Nombre Reconocido:** `Unattended Periodic Acquisition & Autopublication (TASK-R6-03)`
- **Disparadores (Triggers):** `schedule` y `workflow_dispatch` presentes y activos.
- **Expresiones Cron:** `0 11 * * 2,5` (martes y viernes 06:00 Lima / 11:00 UTC).
- **Inputs de Dispatch:** `dry_run` (boolean, default false), `source` (string), `as_of` (string).
- **Permisos:** `contents: write`, `pull-requests: write`.
- **Concurrencia:** `group: periodic-acquisition`, `cancel-in-progress: false`.
- **Timeout del Job:** 30 minutos.

### 4.2 Controles de Seguridad Verificados
- **Cero Interpolación Textual:** No existe ninguna expresión `${{ github.event.inputs... }}` dentro del script Bash; todos los inputs se transfieren exclusivamente al bloque `env:` del paso.
- **Validación Estricta de `as_of`:** Expresión regular `^20[2-9][0-9]-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$` con salida fail-closed.
- **Validación de `source`:** Verificación en `collector/sources.json` contra fuentes autorizadas con salida fail-closed.
- **Sin `eval`:** Se prohíbe el uso de `eval`; los argumentos se construyen mediante un array Bash `CMD_ARGS` expandido con comillas dobles `"${CMD_ARGS[@]}"`.
- **Directivas Shell:** Presencia de `set -euo pipefail` en todos los pasos críticos.
- **Persistencia Remota:** `REMOTE_URL` autenticado con `x-access-token` hacia GitHub, con validación previa de URL remota (`grep -q "github.com/${REPO_NAME}"`) antes de cualquier push a `data-staging`.

---

## 5. Resultados de las Pruebas Técnicas Locales

Ejecutadas íntegramente en el entorno local:

| Suite / Verificación | Comando Ejecutado | Resultado | Código de Salida |
|---|---|---|:---:|
| **Específica R6-03** | `python -m pytest tests/test_staging_persistence.py tests/test_periodic_orchestration_r6_03.py` | **16 passed in 0.63s** | 0 |
| **Regresión Global** | `python -m pytest` | **372 passed in 9.31s** | 0 |
| **Validación de Catálogo** | `python scripts/validate_catalog.py` | **Válido: 112 fichas; modo=publicación no vacía; fecha Lima=2026-11-23** | 0 |
| **Contratos UI** | `node tests/catalog_ui.test.cjs` | **OK: public catalog filtering & degradation scenarios passed** | 0 |
| **Simulación CLI** | `python scripts/editorial_cli.py periodic-cycle --fixtures-dir tests/fixtures/ats --dry-run` | **9 fuentes evaluadas, 15 capturados, 0 errores, PR elegible: NO** | 0 |
| **Validación Estructural YAML** | `python scratch/run_all_validations.py` | **ALL WORKFLOW SECURITY AND STRUCTURE ASSERTIONS PASSED (100% OK)** | 0 |

---

## 6. Certificación de Integridad de Datos

| Recurso Auditado | Identificador / Hash en Git | Estado Canónico |
|---|---|:---:|
| `data/opportunities.seed.json` en `origin/main` | Blob `52e14f4155213b9d4d0ecd874886a1feb7e87c0d` | **112 fichas intactas** |
| `data/opportunities.json` en `origin/main` | Blob `dac5d1175d35d213ccf1f6017c7b13f0a5836efd` | **112 fichas intactas** |
| `origin/data-staging` | Commit `aff0f47a89b3c728bb593e86b249a5265b780243` | **32 candidatos intactos** |
| `collector/sources.json` | 100% idéntico a `origin/main` | **Intacto (cero diff)** |
| `collector/policy.py` | 100% idéntico a `origin/main` | **Intacto (cero diff)** |
| Publicación en Producción | GitHub Pages y Vercel | **Cero mutaciones no autorizadas** |

---

## 7. Dependencias del Proyecto

- **Dependencias agregadas:** Ninguna (0).
- **Dependencias modificadas:** Ninguna (0).
- **Dependencias eliminadas:** Ninguna (0).
- Se preserva el enfoque estricto *OSS-First* utilizando exclusivamente la biblioteca estándar de Python y herramientas nativas del proyecto.

---

## 8. Confirmación de Restricciones Operativas y Ejecución Autorizada

En estricto cumplimiento de la autorización expresa del propietario:
- [x] **Se ejecutó `git commit` autorizado:** Commit `fb47a1850d3c127ee90a871588343469f3b43255`.
- [x] **Se ejecutó `git push origin main` autorizado:** Confirmado en remoto sin rebase destructivo ni force-push.
- [x] **NO se ejecutó merge de otros Pull Requests**.
- [x] **Se ejecutó `workflow_dispatch` remoto exclusivamente en modo `dry_run=true`:** Run ID `46354384927`.
- [x] **NO se realizaron adquisiciones reales ni mutaciones productivas**.
- [x] **NO se modificó la rama `data-staging`** (preservada intacta en commit `aff0f47a89b3c728bb593e86b249a5265b780243`).
- [x] **NO se promovieron candidatos ni publicaron oportunidades** (catálogo canónico intacto con 112 oportunidades).
- [x] **NO se realizaron despliegues ni releases a producción**.

---

## 9. Estado Final y Matriz de Cumplimiento

### Dictamen de Entrega: **`COMPLETED_WITH_LIMITATIONS`**
### Estado de la Tarea: **`COMPLETED_WITH_LIMITATIONS`**

| Criterio de Aceptación | Estado | Evidencia |
|---|:---:|---|
| Corrección de indentación YAML en `.github/workflows/periodic-acquisition.yml` | **CUMPLIDO** | Validado con PyYAML y publicado en commit `fb47a18`. |
| Reconocimiento de triggers `schedule` y `workflow_dispatch` | **CUMPLIDO** | GitHub Actions reconoce el workflow con ID `434953656` y nombre oficial `Unattended Periodic Acquisition & Autopublication (TASK-R6-03)`. |
| Horario cron conservado (`0 11 * * 2,5`) | **CUMPLIDO** | Intacto en el workflow remoto (`0 11 * * 2,5`). |
| Manejo seguro de inputs y argumentos Bash | **CUMPLIDO** | Comprobado en ejecución remota Run `46354384927` (`EVENT_NAME=workflow_dispatch`, `INPUT_DRY_RUN=true`). |
| Lógica de persistencia remota de `data-staging` intacta | **CUMPLIDO** | Paso omitido en dry-run; `origin/data-staging` intacto en `aff0f47a...`. |
| Pruebas locales pasando al 100% | **CUMPLIDO** | 23 unittests y 372/372 suite global aprobadas. |
| Integridad canónica y de staging verificada | **CUMPLIDO** | 112 oportunidades canónicas intactas; 32 candidatos staging intactos. |
| **Publicación remota en `main`** | **CUMPLIDO** | Commit `fb47a1850d3c127ee90a871588343469f3b43255` verificado en `origin/main`. |
| **Validación de `workflow_dispatch` (`dry_run=true`)** | **CUMPLIDO** | Run ID `46354384927` exitoso en 1m 23s sin errores. Artefactos subidos (ID 15346749851). |
| **Primera ejecución programada desatendida** | **PENDIENTE** | **Programada para el martes 1 de diciembre de 2026 (06:00 Lima). Pendiente de observación y certificación final.** |

---

## 10. Siguiente Acción y Continuidad

1. **Observación de la Primera Ejecución Programada Real:**
   - La primera ejecución periódica automática por cron está programada para el **martes 1 de diciembre de 2026 a las 11:00 UTC (06:00 AM hora de Lima)**.
   - Procedimiento de verificación:
     a) Inspeccionar el nuevo Run ID generado por evento `schedule` en GitHub Actions.
     b) Verificar que la rama `data-staging` recibe un nuevo commit de persistencia (`chore(staging): persist unattended acquisition run [skip ci]`).
     c) Comprobar idempotencia frente a la segunda ejecución del viernes 4 de diciembre de 2026.
     d) Confirmar que en caso de promoverse candidatos se crea un PR de integración sin merge automático.
2. **Continuidad de Fase R5:**
   - Una vez comprobada la ejecución periódica programada real, proceder con la ampliación de cobertura de fuentes estatales autorizadas bajo el protocolo asistido/on-demand (INDECOPI/Gob.pe) y continuar con el roadmap previsto.
