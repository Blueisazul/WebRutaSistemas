# INFORME DE INTEGRACIÓN TÉCNICA Y PULL REQUEST: TASK-R6-03
## Integración Controlada de Persistencia de Staging y Workflow Periódico Desatendido

- **Identificador de Tarea:** `TASK-R6-03-INTEGRATION`
- **Proyecto:** Velora (`WebRutaSistemas`)
- **Fase:** R6 — Automatización de Adquisición y Verificación (`R6.5`)
- **Prioridad:** P1 — Desbloqueo operativo de CI/CD
- **Clasificación:** `[REUTILIZACIÓN_INTERNA]` + `[REFACTOR/FIX]`
- **Rama Base:** `origin/main` (`d008f31d0ae33218f98937fde49c0d6afe5c737f`)
- **Rama de Integración:** `integration/r6-03-periodic-acquisition`
- **Fecha de Integración:** 29 de noviembre de 2026
- **Pull Request Oficial:** [#3 - feat(r6): integrate durable periodic acquisition workflow and staging persistence (TASK-R6-03)](https://github.com/Blueisazul/WebRutaSistemas/pull/3)
- **Estado de la Tarea:** `COMPLETED_WITH_LIMITATIONS` (Pull Request #3 abierto hacia `main`, pendiente de revisión humana; la activación del cron en GitHub Actions queda pendiente de la fusión del PR en `main`).

---

## 1. Resumen Ejecutivo y Alcance

En estricto cumplimiento de la autorización y salvaguardas del propietario, se preparó y ejecutó la integración técnica limpia de `TASK-R6-03`:

1. **Aislamiento Total de Producción:** Se utilizó un entorno de trabajo aislado (`git worktree`) basado directamente en `origin/main` (`d008f31d0ae33218f98937fde49c0d6afe5c737f`).
2. **Cero Mutaciones en el Catálogo Canónico:** `data/opportunities.seed.json` y `data/opportunities.json` se conservaron **100% idénticos a `origin/main`** (112 fichas, hashes bit a bit certificados). No se incorporaron vacantes operativas (`OP-112..OP-116` ni `OP-117..OP-138`).
3. **Persistencia Durable Git-Native:** Se integró el soporte para la rama remota huérfana `data-staging` (ya inicializada en `origin` con los commits `ad73b86`, `30d7173` y `aff0f47`), desacoplando el almacenamiento operativo de candidatos de la rama de producción `main`.
4. **Defensa Operativa en CI/CD:** El workflow `.github/workflows/periodic-acquisition.yml` opera con persistencia aislada en `/tmp/staging-repo`, previniendo que modificaciones en `main` bloqueen la sincronización de staging.
5. **Gobernanza Estricta:** Se preservaron las 9 fuentes periódicas autorizadas y la exclusión de fuentes bajo demanda (Decisión 6: Gob.pe/INDECOPI) y radares secundarios (Decisión 7: Postulate.pe y Laboral.pe).

---

## 2. Reconciliación de Discrepancias Documentales

Se investigó y resolvió con certeza técnica la aparente discrepancia sobre el número de registros en `main`:

| Dimensión Auditada | `origin/main` (Remoto GitHub) | Espacio Local de Trabajo | Rama `origin/data-staging` | Integración (`integration/r6-03...`) |
|---|---|---|---|---|
| **Commit HEAD** | `d008f31d0ae33218f98937fde49c0d6afe5c737f` | `d008f31` (+ cambios locales sin commitear) | `aff0f47a89b3c728bb593e86b249a5265b780243` | Basado en `d008f31` |
| **Total Oportunidades** | **112 fichas** | **117 fichas** | 32 candidatos (22 elegibles) | **112 fichas (100% paridad con origin/main)** |
| **Hash SHA-256 Seed** | `a465cd3d9d5072676cd6a1d505e18dae541eb8d18e94812cfb9391c618bec87c` | `40636d2b48b6b465b4b103a33adf9e1f3274ef3827c22b7c73e62bcb341d6567` | No aplica (Schema 1 candidatos) | `a465cd3d9d5072676cd6a1d505e18dae541eb8d18e94812cfb9391c618bec87c` |
| **Hash SHA-256 Snapshot** | `817d1a327f295367e9921c7d5982683f4113d44eecaec1933353582a7949059d` | `44c09a4d7c63b415fa308bb9670153e2196c3f6c50e615df1bb1b81577b0c42b` | No aplica (Schema 1 candidatos) | `817d1a327f295367e9921c7d5982683f4113d44eecaec1933353582a7949059d` |
| **`OP-112` a `OP-116`** | **Ausentes** | Presentes (locales, R5-REL-01) | Ausentes | **Ausentes (Excluidos de este PR)** |
| **`OP-117` a `OP-138`** | **Ausentes** | Ausentes | Evaluadas en staging (22 aptas) | **Ausentes (Excluidos de este PR)** |

**Conclusión:** Las 117 fichas documentadas en el preflight correspondían a una promoción editorial local de R5 (`OP-112..OP-116`) que jamás fue pusheada a `origin/main`. Para este PR puramente técnico, el catálogo se mantiene estrictamente en las **112 fichas canónicas de producción**, evitando mezclar releases de contenido con cambios de infraestructura.

---

## 3. Matriz de Archivos Integrados y Excluidos

### 3.1 Archivos Incluidos en la Rama de Integración
1. `.github/workflows/periodic-acquisition.yml`: Workflow programado (`0 11 * * 2,5`) con sincronización aislada en `/tmp/staging-repo`.
2. `collector/staging_persistence.py`: Módulo de persistencia atómica, bloqueos, respaldos y metadatos.
3. `collector/periodic_orchestrator.py`: Orquestador de 10 etapas del ciclo periódico.
4. `collector/policy.py`: Filtrado dinámico de fuentes autorizadas periódicas.
5. `collector/sources.json`: Declaración formal de `operationMode: "on_demand"` para Gob.pe/INDECOPI y bloqueo de radares.
6. `collector/acquisition_runner.py`: Persistencia incremental por fuente completada.
7. `collector/autopublish.py`: Integración de persistencia, tolerancia en dry-run y seguimiento operacional de candidatos retenidos (`operationalReview`).
8. `collector/pe_connectors.py`: Conectores estandarizados para fuentes peruanas.
9. `collector/assisted_discovery.py`: Módulo auxiliar de descubrimiento asistido.
10. `scripts/editorial_cli.py`: Subcomando `periodic-cycle` y validación de radar.
11. `scripts/init_data_staging_isolated.py`: Inicializador aislado de la rama de staging.
12. `tests/test_staging_persistence.py`: 10 pruebas unitarias de persistencia y concurrencia.
13. `tests/test_periodic_orchestration_r6_03.py`: 6 pruebas de integración de ciclo, políticas e idempotencia.
14. `tests/test_pe_connectors.py` y `tests/test_assisted_discovery.py`: Cobertura de conectores y descubrimiento.
15. `tests/test_periodic_acquisition_ops.py`: Cobertura de operaciones periódicas (con tolerancia Schema 1).
16. `docs/audits/TASK-R6-03-STAGING-PERSISTENCE.md`: Auditoría de arquitectura de persistencia.
17. `docs/audits/TASK-R6-03-ACTIVATION-PREFLIGHT.md`: Auditoría de preflight y mitigación de concurrencia.
18. `docs/audits/TASK-R6-03-REMOTE-ACTIVATION-REPORT.md`: Informe de activación remota en `data-staging`.
19. `docs/audits/TASK-R6-03-INTEGRATION-REPORT.md`: Este informe de integración y PR.
20. `docs/roadmap/VELORA-MASTER-ROADMAP.md`: Actualización del Roadmap Maestro.

### 3.2 Archivos Excluidos Categóricamente
- `data/opportunities.seed.json` (intacto en 112 fichas).
- `data/opportunities.json` (intacto en 112 fichas).
- `data/candidates/inbox.local.json` y `inbox.json` (datos operativos en `origin/data-staging`).
- `data/candidates/staging-metadata.json` (datos operativos en `origin/data-staging`).
- `artifacts/` (reportes de ejecución temporal).
- Módulos experimentales o scripts de tareas R5 pendientes (`assisted_discovery.py`, etc.).

---

## 4. Gobernanza y Fuentes Verificadas

- **9 Fuentes Periódicas Autorizadas:** `lever-fintual`, `lever-kavak`, `ositran-convocatorias`, `defensoria-del-pueblo-cas`, `utp-hiringroom-campus`, `stefanini-hiringroom`, `canvia-hiringroom`, `myapps-hiringroom`, `efitec-hiringroom`.
- **Exclusiones Mandatarias Cumplidas:**
  - `gobpe-indecopi-convocatorias`: **Excluida** (`on_demand_only_decision_6`, Decisión 6).
  - `postulate-pe-radar` y `laboral-pe-radar`: **Excluidas** (`source_disabled`, Decisión 7).
  - `greenhouse-sandbox`: **Excluida** (descartada en `TASK-FIX-EXP-01`).
  - `sunat-convocatorias` y `reniec-convocatorias`: **Excluidas** (fail-closed).

---

## 5. Resultados de las Pruebas en la Rama de Integración

Ejecutadas íntegramente dentro de `C:\Users\sant1\Downloads\EmpleoWeb-r6-03-wt`:

1. **Pruebas Específicas de Persistencia y Orquestación:**
   `python -m pytest tests/test_staging_persistence.py tests/test_periodic_orchestration_r6_03.py`  
   $\rightarrow$ **16 passed in 0.44s** (100% PASS).
2. **Suite Global de Regresión:**
   `python -m pytest`  
   $\rightarrow$ **372 passed in 10.1s** (0 regresiones, 100% PASS).
3. **Validación del Catálogo Canónico:**
   `python scripts/validate_catalog.py`  
   $\rightarrow$ **Válido: 112 fichas; modo=publicación no vacía; fecha Lima=2026-11-23** (100% PASS).
4. **Pruebas de UI y Degradación:**
   `node tests/catalog_ui.test.cjs`  
   $\rightarrow$ **OK: public catalog filtering scenarios passed. OK: root/Pages paths and failed-catalog degradation scenarios passed.** (100% PASS).
5. **Verificación de CLI Editorial:**
   `python scripts/editorial_cli.py --help` $\rightarrow$ PASS.  
   `python scripts/editorial_cli.py periodic-cycle --help` $\rightarrow$ PASS.
6. **Simulación Dry-Run con Fixtures:**
   `python scripts/editorial_cli.py periodic-cycle --fixtures-dir tests/fixtures/ats --dry-run`  
   $\rightarrow$ **PASS (9 fuentes evaluadas, 0 escrituras, 0 errores, PR elegible: False)**.

---

## 6. Dictamen de Integración

**`COMPLETED_WITH_LIMITATIONS`**

- **Pull Request Generado:** [PR #3 en Blueisazul/WebRutaSistemas](https://github.com/Blueisazul/WebRutaSistemas/pull/3)
- **Rama Base:** `main`
- **Rama Head:** `integration/r6-03-periodic-acquisition`
- **Estado Actual:** Abierto (`open`) para revisión humana.
- **Acciones Posteriores Requeridas:**
  1. Revisión de código por el propietario en la interfaz de GitHub.
  2. Fusión (merge) del PR #3 a `main` por el propietario.
  3. Tras la fusión a `main`, el workflow programado `.github/workflows/periodic-acquisition.yml` quedará oficialmente registrado y activo en GitHub Actions.
