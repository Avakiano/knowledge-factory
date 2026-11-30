#!/usr/bin/env python3
"""Instalador idempotente de knowledge-factory.

No copia nada a ciegas: verifica que el plugin existe y valida, crea el directorio de banderas si
falta, y crea los crons SOLO si no estan. Correr dos veces seguidas no cambia nada.

    python scripts/install.py            # instala
    python scripts/install.py --dry-run  # muestra que haria
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERMES = os.environ.get("KF_HERMES_BIN") or "hermes"
PLUGIN = os.path.abspath(os.environ.get("KF_PLUGIN_PATH") or os.path.join(REPO, "plugin"))
TOOLS = os.path.abspath(os.environ.get("KF_TOOLS_DIR") or os.path.join(REPO, "tools"))
SCRIPTS = os.path.abspath(os.environ.get("KF_SCRIPTS_DIR") or os.path.join(REPO, "scripts"))
PY_NIGHTLY = os.environ.get("KF_PYTHON") or sys.executable
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import kf_paths  # resolvedor unico de paths (KF_STORE_DIR > KF_FLAG_DIR > KF_FLAGS_DIR)
FLAGS = kf_paths.flag_dir()

CRONS = [
    {"name": "knowledge-curator", "schedule": "40 1 * * *",
     "script": "knowledge-curator-nightly.py", "interpreter": PY_NIGHTLY},
]
TOOLS_ESPERADOS = ("flag_knowledge.py", "curator.py", "recipe_tool.py")


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", **kw)


CRON_JOBS = kf_paths.cron_jobs()


def _crons_existentes():
    """Crons existentes leidos del registro GLOBAL (KF_CRON_JOBS).

    `hermes cron list` es POR PERFIL: desde un perfil distinto del default no ve el job,
    y install --dry-run decia "crearia el cron" para un job que ya existe (auditoria
    29-nov). El registro global es agnóstico del perfil.
    """
    try:
        with open(CRON_JOBS, encoding="utf-8") as fh:
            existentes = {j.get("name") for j in (json.load(fh).get("jobs") or []) if j.get("name")}
    except Exception:
        existentes = set()
    return {c["name"] for c in CRONS if c["name"] in existentes}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    hechos, ya, fallos = [], [], []

    # 1. plugin presente y valido
    if not os.path.isdir(PLUGIN):
        fallos.append("no existe el plugin en %s" % PLUGIN)
    else:
        r = _run([HERMES, "plugins", "validate", PLUGIN])
        if r.returncode == 0 and "passed" in ((r.stdout or "") + (r.stderr or "")).lower():
            ya.append("el plugin ya esta instalado y valida")
        else:
            fallos.append("el plugin no valida: %s" % ((r.stdout or r.stderr)[:200]))

    # 2. tools presentes
    for t in TOOLS_ESPERADOS:
        p = os.path.join(TOOLS, t)
        if os.path.exists(p):
            ya.append("%s presente" % t)
        else:
            fallos.append("falta la herramienta %s (copiar desde el repo tools/)" % p)

    # 3. directorio de banderas
    if os.path.isdir(FLAGS):
        ya.append("directorio de banderas presente")
    elif a.dry_run:
        hechos.append("crearia %s" % FLAGS)
    else:
        os.makedirs(FLAGS, exist_ok=True)
        hechos.append("creado %s" % FLAGS)

    # 4. crons
    existentes = _crons_existentes()
    for c in CRONS:
        if c["name"] in existentes:
            ya.append("cron '%s' ya existe" % c["name"])
            continue
        if not os.path.exists(os.path.join(SCRIPTS, c["script"])):
            fallos.append("falta el script nocturno %s" % os.path.join(SCRIPTS, c["script"]))
            continue
        if a.dry_run:
            hechos.append("crearia el cron '%s' (%s)" % (c["name"], c["schedule"]))
            continue
        r = _run([HERMES, "cron", "create", c["schedule"], "--name", c["name"],
                  "--script", c["script"], "--interpreter", c["interpreter"],
                  "--no-agent", "--deliver", "local", "--failure-deliver", "origin"])
        (hechos if r.returncode == 0 else fallos).append(
            "cron '%s': %s" % (c["name"], "creado" if r.returncode == 0 else (r.stdout or r.stderr)[:160]))

    print("INSTALACION" + (" (ensayo)" if a.dry_run else ""))
    for x in hechos:
        print("  hecho   " + x)
    for x in ya:
        print("  ya      " + x)
    for x in fallos:
        print("  FALLA   " + x)
    return 0 if not fallos else 1


if __name__ == "__main__":
    raise SystemExit(main())
