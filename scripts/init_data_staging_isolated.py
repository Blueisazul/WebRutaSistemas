#!/usr/bin/env python3
"""Script de inicialización aislada para la rama data-staging (TASK-R6-03).

Protección obligatoria del entorno local:
- No ejecuta checkout --orphan ni rm -rf en el árbol de trabajo actual.
- Opera en un directorio temporal completamente aislado.
- En modo por defecto (--dry-run), valida y muestra el commit sin publicar.
- Requiere autorización y bandera explícita --apply para realizar git push.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_remote_branch_exists(remote: str = "origin", branch: str = "data-staging") -> bool:
    """Verifica si la rama ya existe en el repositorio remoto usando ls-remote."""
    try:
        res = subprocess.run(
            ["git", "ls-remote", "--heads", remote, branch],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        return bool(res.stdout.strip())
    except subprocess.CalledProcessError as err:
        print(f"ADVERTENCIA: No se pudo consultar referencias remotas: {err}", file=sys.stderr)
        return False


def get_remote_url(remote: str = "origin") -> str:
    """Obtiene la URL configurada para el remoto especificado."""
    try:
        res = subprocess.run(
            ["git", "remote", "get-url", remote],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except subprocess.CalledProcessError:
        return ""


def initialize_staging_isolated(apply: bool = False, remote: str = "origin") -> int:
    print("=== PROCEDIMIENTO AISLADO DE INICIALIZACIÓN: data-staging ===")
    print(f"Modo: {'APLICACIÓN REAL (con autorización)' if apply else 'SIMULACIÓN SEGURA (dry-run por defecto)'}")

    remote_url = get_remote_url(remote)
    if not remote_url:
        print(f"ERROR: No se pudo determinar la URL remota para '{remote}'.", file=sys.stderr)
        return 1

    print(f"Remoto objetivo: {remote} ({remote_url})")

    # 1. Verificar si ya existe en remoto
    if check_remote_branch_exists(remote, "data-staging"):
        print("\nAVISO: La rama 'data-staging' YA EXISTE en el origen remoto.")
        print("No se requiere reinicialización. El workflow puede consumirla directamente.")
        return 0

    print("Verificación de origen remoto: Rama 'data-staging' no encontrada (confirmado ausente).")

    # 2. Operación en directorio temporal aislado
    with tempfile.TemporaryDirectory(prefix="velora_staging_init_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        print(f"Creando entorno aislado en: {tmp_path}")

        # Inicializar repositorio git temporal
        subprocess.run(["git", "init", "-b", "data-staging"], cwd=tmp_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Blueisazul"], cwd=tmp_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "N00214419@upn.pe"], cwd=tmp_dir, check=True, capture_output=True)

        # Crear estructura Schema 1
        candidates_dir = tmp_path / "data" / "candidates"
        candidates_dir.mkdir(parents=True, exist_ok=True)

        inbox_payload = {"schemaVersion": 1, "candidates": []}
        meta_payload = {"schemaVersion": 1, "lastCycle": None, "sources": {}}

        (candidates_dir / "inbox.json").write_text(json.dumps(inbox_payload, indent=2) + "\n", encoding="utf-8")
        (candidates_dir / "staging-metadata.json").write_text(json.dumps(meta_payload, indent=2) + "\n", encoding="utf-8")

        # Commit inicial en el repositorio temporal
        subprocess.run(["git", "add", "-f", "data/candidates/inbox.json", "data/candidates/staging-metadata.json"], cwd=tmp_dir, check=True)
        subprocess.run(["git", "commit", "-m", "chore(staging): initialize durable staging persistence branch [skip ci]"], cwd=tmp_dir, check=True)

        log_res = subprocess.run(["git", "log", "-1", "--stat"], cwd=tmp_dir, capture_output=True, text=True, check=True)
        print("\n--- Estructura del Commit Creado en Aislamiento ---")
        print(log_res.stdout)

        if not apply:
            print("--- SALVAGUARDA DE AUTORIZACIÓN ---")
            print("Modo dry-run activo. No se realizaron operaciones remotas.")
            print("Para publicar esta rama en el origen remoto, ejecute con autorización explícita:")
            print(f"  python scripts/init_data_staging_isolated.py --apply")
            print("O alternativamente mediante git push directo:")
            print(f"  git push {remote_url} data-staging:data-staging")
            return 0

        # Publicar hacia el remoto
        print("Ejecutando git push hacia el origen remoto...")
        subprocess.run(["git", "remote", "add", "origin", remote_url], cwd=tmp_dir, check=True)
        push_res = subprocess.run(["git", "push", "origin", "data-staging"], cwd=tmp_dir, capture_output=True, text=True)

        if push_res.returncode == 0:
            print("ÉXITO: Rama 'data-staging' publicada en el repositorio remoto.")
            return 0
        else:
            print(f"ERROR al hacer push: {push_res.stderr}", file=sys.stderr)
            return push_res.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Inicialización aislada de data-staging")
    parser.add_argument("--apply", action="store_true", help="Aplica la publicación en remoto (por defecto dry-run)")
    parser.add_argument("--remote", default="origin", help="Nombre del remoto (por defecto origin)")
    args = parser.parse_args()

    return initialize_staging_isolated(apply=args.apply, remote=args.remote)


if __name__ == "__main__":
    sys.exit(main())
