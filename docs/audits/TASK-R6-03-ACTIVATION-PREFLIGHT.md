# INFORME TÉCNICO DE PREFLIGHT DE ACTIVACIÓN: TASK-R6-03
## Preparación Operativa para la Persistencia Durable y Workflow Periódico Desatendido

- **Identificador de Tarea:** `TASK-R6-03-ACTIVATION-PREFLIGHT`
- **Proyecto:** Velora (`WebRutaSistemas`)
- **Fase:** R6 — Automatización de Adquisición y Verificación (`R6.4`)
- **Prioridad:** P1 (Desbloqueo operativo de adquisición periódica)
- **Clasificación:** `[REUTILIZACIÓN_INTERNA]` + `[REFACTOR/FIX]`
- **Fecha de Evaluación:** 29 de noviembre de 2026
- **Dictamen Final:** `READY_FOR_OWNER_AUTHORIZATION` (Preflight completado satisfactoriamente; cero mutaciones remotas ejecutadas; procedimiento aislado listo para autorización del propietario)

---

## 1. Resumen Ejecutivo de Preflight

Se ha completado el preflight integral de activación operativa para la persistencia durable de staging (`TASK-R6-03`).

El diagnóstico del repositorio confirmó:
1. **Implementación de Software:** Los módulos de persistencia atómica (`collector/staging_persistence.py`), orquestación de ciclo (`collector/periodic_orchestrator.py`), filtrado determinista de fuentes (`collector/policy.py`), evaluación determinista con seguimiento de candidatos retenidos (`collector/autopublish.py`) y la CLI editorial (`scripts/editorial_cli.py periodic-cycle`) se encuentran 100% implementados y validados.
2. **Defensa Operativa del Workflow (`periodic-acquisition.yml`):** Se identificó y resolvió una vulnerabilidad de concurrencia de ramas en Git: si el ciclo periódico promueve oportunidades y muta `data/opportunities.seed.json` en el árbol de trabajo, una instrucción `git checkout data-staging` fallaría abruptamente impidiendo persistir el staging o crear el Pull Request. Se implementó una arquitectura de persistencia mediante repositorio temporal aislado (`/tmp/staging-repo`), garantizando que la rama `main` jamás experimente cambios de rama mientras existan modificaciones en el catálogo.
3. **Estado de `data-staging`:** Se constató documental y técnicamente mediante `git ls-remote` y `git branch -a` que la rama `data-staging` **no existe local ni remotamente en `origin`**.
4. **Protección del Workspace:** Queda formalmente prohibida la ejecución de comandos destructivos en el árbol de trabajo (`git checkout --orphan data-staging`, `git rm -rf .`, `git clean -fdx`). Se diseñó e implementó el script `scripts/init_data_staging_isolated.py` que realiza la inicialización en un directorio temporal aislado con cero impacto en el árbol local.

---

## 2. Estado Comprobado del Repositorio y Referencias Git

### 2.1 Rama Activa y HEAD
- **Rama Local Activa:** `main`
- **HEAD Local:** `d008f31d0ae33218f98937fde49c0d6afe5c737f` (`fix(catalog): enforce strict opportunity deadline expiration and withdraw greenhouse (TASK-FIX-EXP-01)`).
- **Relación con `origin/main`:** Al día (`up to date with 'origin/main'`).
- **Commits Locales Destinados a Producción:** 0 commits realizados en esta sesión.

### 2.2 Auditoría de la Rama `data-staging`
- **Consulta Local (`git branch -a`):** No existe referencia local `data-staging`.
- **Consulta Remota (`git ls-remote --heads origin data-staging`):** Salida vacía (código de salida 0). La rama `data-staging` no existe en `github.com/Blueisazul/WebRutaSistemas`.
- **Conclusión Técnica:** La automatización no puede considerarse operativa hasta que dicha rama sea inicializada con autorización del propietario.

---

## 3. Auditoría del Workflow `.github/workflows/periodic-acquisition.yml`

| Parámetro / Componente | Configuración Implementada | Justificación y Validación Técnica |
|---|---|---|
| **Programación Cron** | `"0 11 * * 2,5"` | Martes y Viernes a las 11:00 UTC (06:00 AM hora civil de Lima, UTC-5). Cumple con el calendario de menor carga. |
| **Desencadenador Manual** | `workflow_dispatch` | Permite ejecución a demanda con parámetros: `dry_run` (booleano), `source` (filtro opcional) y `as_of` (corte determinista). |
| **Permisos Mínimos** | `contents: write`, `pull-requests: write` | Estrictamente necesarios para: 1) actualizar la rama `data-staging`; 2) crear rama de integración y abrir Pull Request hacia `main`. Cero permisos administrativos. |
| **Control de Concurrencia** | `group: periodic-acquisition`, `cancel-in-progress: false` | Previene colisiones entre ejecuciones simultáneas; las corridas programadas esperan en cola sin cancelar ejecuciones en progreso. |
| **Aislamiento de Staging** | Repositorio temporal `/tmp/staging-repo` | Clona y actualiza `data-staging` sin conmutar ramas en el runner principal, protegiendo las mutaciones canónicas en `data/opportunities.seed.json`. |
| **Condición de Pull Request** | `total_promoted_canonical > 0` | Si no hay oportunidades promovidas, el paso de PR se omite (`echo "Cero oportunidades nuevas promovidas..."`). Garantiza cero PRs vacíos. |
| **Despliegue a Producción** | **DESHABILITADO / INEXISTENTE** | El workflow no realiza merge a `main` ni dispara despliegues a GitHub Pages / Vercel. La publicación requiere revisión humana y aprobación de PR por el propietario. |

---

## 4. Verificación de Exclusiones de Fuentes y Gobernanza

La ejecución de `collector/policy.py` sobre `collector/sources.json` certificó la siguiente segregación:

### 4.1 Fuentes Periódicas Autorizadas (9 Fuentes Activas)
1. `lever-fintual` (Lever ATS — Fintual)
2. `lever-kavak` (Lever ATS — Kavak)
3. `ositran-convocatorias` (Sector Público — OSITRÁN)
4. `defensoria-del-pueblo-cas` (Sector Público — Defensoría del Pueblo CAS)
5. `utp-hiringroom-campus` (HiringRoom ATS — UTP Empleabilidad)
6. `stefanini-hiringroom` (HiringRoom ATS — Stefanini TI)
7. `canvia-hiringroom` (HiringRoom ATS — Canvia TI)
8. `myapps-hiringroom` (HiringRoom ATS — MyApps TI)
9. `efitec-hiringroom` (HiringRoom ATS — Efitec TI)

### 4.2 Fuentes Excluidas Categóricamente (Cumplimiento de Decisiones)
- `gobpe-indecopi-convocatorias`: **EXCLUIDA** (`on_demand_only_decision_6`). En cumplimiento estricto de la **Decisión 6** (operación asistida local bajo demanda).
- `postulate-pe-radar`: **EXCLUIDA** (`source_disabled`). En cumplimiento de la **Decisión 7** (radar manual auxiliar, sin extracción automatizada).
- `laboral-pe-radar`: **EXCLUIDA** (`source_disabled`). En cumplimiento de la **Decisión 7** (retirada por inestabilidad y falta de autorización de reemisión).
- `greenhouse-sandbox`: **EXCLUIDA** (`source_not_found`). Retirada y deshabilitada en `TASK-FIX-EXP-01`.
- `sunat-convocatorias` / `reniec-convocatorias`: **EXCLUIDAS** (`source_disabled`). Deshabilitadas *fail-closed* por barreras de acceso dinámicas.

---

## 5. Salvaguardas Canónicas y Hashes de Integridad

Se midió la integridad criptográfica de los catálogos antes y después de todas las pruebas y simulaciones:

| Archivo | Hash SHA-256 (Inicial) | Hash SHA-256 (Final) | Estado |
|---|---|---|---|
| `data/opportunities.seed.json` | `40636d2b48b6b465b4b103a33adf9e1f3274ef3827c22b7c73e62bcb341d6567` | `40636d2b48b6b465b4b103a33adf9e1f3274ef3827c22b7c73e62bcb341d6567` | **100% INTACTO** |
| `data/opportunities.json` | `44c09a4d7c63b415fa308bb9670153e2196c3f6c50e615df1bb1b81577b0c42b` | `44c09a4d7c63b415fa308bb9670153e2196c3f6c50e615df1bb1b81577b0c42b` | **100% INTACTO** |

---

## 6. Resultados de las Pruebas Ejecutadas

1. **Pruebas Unitarias de Persistencia y Orquestación:**
   `python -m pytest tests/test_staging_persistence.py tests/test_periodic_orchestration_r6_03.py`  
   $\rightarrow$ **16 passed in 0.42s** (100% de cobertura de escenarios de concurrencia, corrupción, anti-truncamiento y políticas).
2. **Suite Global de Regresión:**
   `python -m pytest`  
   $\rightarrow$ **372 passed in 10.12s** (cero regresiones en la base de código completa).
3. **Validación Canónica:**
   `python scripts/validate_catalog.py`  
   $\rightarrow$ **Válido: 117 fichas; modo=publicación no vacía; fecha Lima=2026-11-29**.
4. **Contratos de UI y Resiliencia Frontend:**
   `node tests/catalog_ui.test.cjs`  
   $\rightarrow$ **OK: public catalog filtering scenarios passed. OK: root/Pages paths and failed-catalog degradation scenarios passed.**
5. **Simulación en Seco de la CLI Editorial:**
   `python scripts/editorial_cli.py periodic-cycle --fixtures-dir tests/fixtures/ats --dry-run`  
   $\rightarrow$ **9 fuentes evaluadas, 0 promovidas, 0 errores, elegible para PR: NO.**

---

## 7. Procedimiento Seguro para Inicialización de `data-staging`

Para inicializar la rama sin poner en riesgo el árbol de trabajo local, se preparó el script `scripts/init_data_staging_isolated.py`.

### Opción 1: Ejecución Asistida (Recomendada)
```bash
# Paso A: Simular y verificar sin publicar (dry-run por defecto)
python scripts/init_data_staging_isolated.py

# Paso B: Publicar en GitHub tras autorización explícita
python scripts/init_data_staging_isolated.py --apply
```

### Opción 2: Ejecución Manual en Directorio Temporal
```bash
# 1. Crear directorio temporal completamente aislado
TMP_INIT=$(mktemp -d 2>/dev/null || mktemp -d -t 'velora_staging')

# 2. Inicializar repositorio Git en el directorio temporal
git -C "$TMP_INIT" init -b data-staging
git -C "$TMP_INIT" remote add origin "$(git remote get-url origin)"

# 3. Crear estructura canónica Schema 1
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

# 5. Publicar hacia el remoto (REQUIERE AUTORIZACIÓN DEL PROPIETARIO)
git -C "$TMP_INIT" push origin data-staging

# 6. Eliminar directorio temporal
rm -rf "$TMP_INIT"
```

---

## 8. Procedimiento de Smoke Test Posterior a la Inicialización

Una vez autorizada y publicada la rama remota `data-staging`:

1. **Confirmar Existencia Remota:**
   ```bash
   git ls-remote --heads origin data-staging
   # Debe retornar el hash SHA del commit inicial
   ```
2. **Ejecutar Prueba de Humo en Modo Simulación (`dry-run`):**
   - Ir a GitHub $\rightarrow$ pestaña **Actions** $\rightarrow$ seleccionar workflow **"Unattended Periodic Acquisition & Autopublication (TASK-R6-03)"**.
   - Hacer clic en **Run workflow** seleccionando la casilla `dry_run: true`.
   - Comprobar que:
     - El paso *Retrieve or Initialize Staging Branch* reporte descarga exitosa de `inbox.json`.
     - El ciclo de adquisición evalúe las 9 fuentes autorizadas.
     - Ningún cambio sea commiteado a `data-staging`.
     - Ningún Pull Request sea generado.
3. **Verificar Estado Canónico:**
   - Comprobar que `main` y los catálogos permanezcan 100% inalterados.

---

## 9. Archivos Modificados / Nuevos en el Preflight

- `.github/workflows/periodic-acquisition.yml`: Fortalecido con arquitectura de repositorio temporal `/tmp/staging-repo` para aislar `data-staging` de mutaciones en `main`.
- `scripts/init_data_staging_isolated.py`: Script de inicialización segura en aislamiento temporal.
- `docs/audits/TASK-R6-03-STAGING-PERSISTENCE.md`: Documentación actualizada eliminando comandos destructivos locales y estandarizando `inbox.json`.
- `docs/audits/TASK-R6-03-ACTIVATION-PREFLIGHT.md`: Este informe de preflight.

---

## 10. Dictamen Final

**Dictamen:** `READY_FOR_OWNER_AUTHORIZATION`

La base técnica, las suites de prueba, las salvaguardas de gobernanza y los mecanismos de aislamiento están 100% listos y certificados. No se ha ejecutado ninguna operación remota de escritura. El sistema queda en espera de la autorización explícita del propietario para la inicialización de la rama remota `data-staging`.
