#!/usr/bin/env python3
"""Chequeo de salud de knowledge-factory. Codigo 0 = todo verde, 1 = algo fallo."""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys

PY = sys.executable
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERMES = os.environ.get("KF_HERMES_BIN") or "hermes"
PLUGIN = os.path.abspath(os.environ.get("KF_PLUGIN_PATH") or os.path.join(REPO, "plugin"))
TOOLS = os.path.abspath(os.environ.get("KF_TOOLS_DIR") or os.path.join(REPO, "tools"))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import kf_paths  # resolvedor unico de paths (KF_STORE_DIR > KF_FLAG_DIR > KF_FLAGS_DIR)
FLAGS = kf_paths.flag_dir()
RECIPES = kf_paths.recipes_dir()
CRON_JOBS = kf_paths.cron_jobs()


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", **kw)


def chequeos():
    res = []

    r = _run([HERMES, "plugins", "validate", PLUGIN])
    res.append(("plugin valida", r.returncode == 0 and "passed" in ((r.stdout or "") + (r.stderr or "")).lower(),
                ((r.stdout or r.stderr).strip().splitlines() or [""])[-1][:90]))

    for nombre in ("flag_knowledge.py", "curator.py", "recipe_tool.py"):
        p = os.path.join(TOOLS, nombre)
        r = _run([PY, p, "--help"])
        res.append(("tool " + nombre, r.returncode in (0, 2) and os.path.exists(p),
                    "responde" if r.returncode in (0, 2) else (r.stderr or "")[:80]))

    abiertas = total = 0
    es_bandera = re.compile(r"^20\d\d-\d\d\.jsonl$")
    for f in glob.glob(os.path.join(FLAGS, "*.jsonl")):
        if not es_bandera.match(os.path.basename(f)):
            # solo archivos de banderas: el ledger e inyecciones se cuentan como
            # banderas ("50 totales" con 1 real — auditoria 29-nov)
            continue
        with open(f, encoding="utf-8") as fh:
            lineas = fh.read().splitlines()
        for linea in lineas:
            if not linea.strip():
                continue
            try:
                d = json.loads(linea)
            except Exception:
                continue
            total += 1
            if d.get("status") == "open":
                abiertas += 1
    res.append(("banderas legibles", True, "%d totales, %d abiertas" % (total, abiertas)))

    validas = rotas = 0
    for f in sorted(glob.glob(os.path.join(RECIPES, "*.yaml"))):
        r = _run([PY, os.path.join(TOOLS, "recipe_tool.py"), f, "--json"])
        try:
            j = json.loads(r.stdout)
            if j.get("ok"):
                validas += 1
            else:
                rotas += 1
        except Exception:
            rotas += 1
    res.append(("recetas", validas > 0, "%d validas, %d rechazadas (las rechazadas pueden ser casos negativos)" % (validas, rotas)))

    # `hermes cron list` es POR PERFIL: si este doctor corre en un perfil distinto del
    # default, el job existe pero no aparece (falso rojo — auditoria 29-nov). El registro
    # global de crons es KF_CRON_JOBS (KF_HOME/cron/jobs.json por default): se busca ALLI.
    jid, estado = "", ""
    try:
        with open(CRON_JOBS, encoding="utf-8") as fh:
            for job in (json.load(fh).get("jobs") or []):
                if job.get("name") == "knowledge-curator":
                    jid = job.get("id") or ""
                    estado = job.get("state") or ("paused" if not job.get("enabled") else "enabled")
                    break
    except Exception:
        jid = ""
    if not jid:
        res.append(("cron del curador", False, "el job no existe (crear con scripts/install.py)"))
    elif estado == "paused":
        # existe PERO esta pausado: rojo, pero claramente DISTINTO de "no existe"
        # (el falso negativo original). La pausa puede ser decision del dueno o
        # accidental; el detalle lleva el id para reactivarla con `hermes cron resume`.
        res.append(("cron del curador", False,
                    "job existe (id %s) pero esta PAUSADO — reactivar con hermes cron resume" % jid))
    else:
        r = _run([HERMES, "cron", "runs", jid])
        texto = (r.stdout or "") + (r.stderr or "")
        ok_cron = "completed" in texto
        ultima = texto.strip().splitlines()[-1][:70] if texto.strip() else "sin runs"
        res.append(("ultimo run del curador", ok_cron, ultima))
    return res


def main():
    print("SALUD knowledge-factory")
    fallos = 0
    for nombre, ok, detalle in chequeos():
        print("  %-5s %-24s %s" % ("OK" if ok else "FALLA", nombre, detalle))
        if not ok:
            fallos += 1
    print("  " + ("todo verde" if not fallos else "%d chequeo(s) en rojo" % fallos))
    return 0 if not fallos else 1


if __name__ == "__main__":
    raise SystemExit(main())
