#!/usr/bin/env python3
"""Auditor de skills — NO escribe skills, solo las mira.

Motivo: Hermes ya tiene su propio loop de aprendizaje (`agent/background_review.py`) que reescribe
la biblioteca de skills despues de cada turno. Ese loop es nativo y no se toca. Lo que falta no es
otro escritor: es alguien que lea lo escrito y detecte duplicacion o contradiccion.

Este auditor corre de noche y solo produce BANDERAS (nunca edita una SKILL.md).

    python tools/skills_audit.py                 # informa
    python tools/skills_audit.py --flag          # ademas levanta banderas
    python tools/skills_audit.py --dias 2
"""
from __future__ import annotations

import argparse
import collections
import datetime
import glob
import os
import re
import subprocess
import sys

import kf_paths  # resolvedor unico de paths

SKILLS = kf_paths.skills_dir()
FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flag_knowledge.py")


def _norm(linea: str) -> str:
    sin = re.sub(r"[^a-z0-9\u00e1\u00e9\u00ed\u00f3\u00fa\u00f1 ]", " ", linea.lower())
    return re.sub(r"\s+", " ", sin).strip()


def auditar(dias: int = 1, min_chars: int = 60):
    desde = (datetime.datetime.now() - datetime.timedelta(days=dias)).timestamp()
    mods = [f for f in glob.glob(os.path.join(SKILLS, "**", "SKILL.md"), recursive=True)
            if os.path.getmtime(f) >= desde]
    problemas = []
    for f in mods:
        try:
            lineas = [l.strip() for l in open(f, encoding="utf-8", errors="replace").read().splitlines()]
        except Exception:
            continue
        cuenta = collections.Counter(n for n in (_norm(l) for l in lineas) if len(n) >= min_chars)
        dups = {n: c for n, c in cuenta.items() if c >= 2}
        if dups:
            nombre = os.path.basename(os.path.dirname(f))
            ejemplo = list(dups)[0][:160]
            problemas.append({"skill": nombre, "archivo": f, "duplicados": len(dups),
                              "veces": sum(dups.values()), "ejemplo": ejemplo})
    return {"revisadas": len(mods), "con_duplicados": len(problemas), "detalle": problemas}


def levantar_banderas(res):
    n = 0
    for p in res["detalle"]:
        cmd = [sys.executable, FLAG,
               "--deficit", "La skill %s tiene %d lecciones duplicadas (%d lineas repetidas): el mismo aprendizaje escrito mas de una vez, probablemente por dos loops de escritura." % (p["skill"], p["duplicados"], p["veces"]),
               "--tried", "lectura del archivo modificado hoy",
               # Destino EXPLICITO con prefijo skill: el curador lo resuelve por nombre de
               # carpeta y parchea la SKILL.md directamente (antes: "consolidar en una sola
               # leccion dentro de <skill>" era texto libre, nunca se ruteaba a la skill y
               # cada noche se creaba una pagina nueva en el store con el problema igual).
               "--suggest", "skill:%s — consolidar las lecciones duplicadas en una sola dentro de esta skill" % p["skill"],
               "--agent", "skills_audit", "--kind", "stale"]
        if subprocess.run(cmd, capture_output=True).returncode == 0:
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=1)
    ap.add_argument("--flag", action="store_true")
    a = ap.parse_args()
    res = auditar(a.dias)
    print("AUDITORIA DE SKILLS")
    print("  revisadas hoy: %d" % res["revisadas"])
    print("  con duplicados: %d" % res["con_duplicados"])
    for p in res["detalle"][:10]:
        print("   - %-38s duplicados=%-2d veces=%-3d %s" % (p["skill"], p["duplicados"], p["veces"], p["ejemplo"][:70]))
    if a.flag and res["detalle"]:
        print("  banderas levantadas: %d" % levantar_banderas(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
