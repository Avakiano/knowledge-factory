#!/usr/bin/env python3
"""Ejecutor de recetas de knowledge-factory.

El portero (validar) corre ANTES de cualquier paso. Si la receta no pasa, no se ejecuta nada.

LEY 6 (la que hace que esto ahorre tokens): la salida cruda de un paso NO entra al contexto.
Al registro y al reporte solo vuelven:
  - la evidencia (ruta del artefacto) y
  - el veredicto del gate (paso / no paso).

Cada paso se ejecuta como un comando con timeout propio; su stdout/stderr se guarda en un archivo
bajo `runs/<receta>-<ts>/`, y el reporte solo dice si salio bien y donde quedo la evidencia.

Uso:
    python recipe_tool.py receta.yaml                    # valida (portero)
    python recipe_tool.py receta.yaml --run              # valida y ejecuta
    python recipe_tool.py receta.yaml --run --dry-run    # valida y muestra el plan
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import subprocess
import sys
import time

import kf_paths  # resolvedor unico de paths

SKILLS = kf_paths.skills_dir()
RUNS = kf_paths.runs_dir()
_REQ_RECETA = ("name", "trigger", "pasos", "techo_tokens")
_REQ_PASO = ("id", "skill", "hace", "evidencia", "gate")



def _posix(ruta):
    """Normaliza separadores a '/' para que los registros no salgan con '\\\\mezclados'."""
    return str(ruta).replace("\\", "/")

def _cargar(ruta):
    import yaml
    with open(ruta, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _flag_on_failure(datos):
    """Read the closing flag key: canonical `flag_on_failure`, silent legacy alias.

    Old recipes written with `bandera_si_falla` keep working without a warning;
    no other behavior changes.
    """
    cierre = datos.get("cierre") or {}
    if not isinstance(cierre, dict):
        return False
    if "flag_on_failure" in cierre:
        return bool(cierre["flag_on_failure"])
    # silent backward-compatible read of the pre-i18n key
    return bool(cierre.get("bandera_si_falla", False))


def _indice_skills():
    return {os.path.basename(os.path.dirname(r)).lower(): r
            for r in glob.glob(os.path.join(SKILLS, "**", "SKILL.md"), recursive=True)}


# ---------------------------------------------------------------- portero
def validar(ruta):
    errores, avisos = [], []
    if not os.path.exists(ruta):
        return {"ok": False, "errores": ["la receta no existe: %s" % ruta], "avisos": [], "pasos": 0}
    try:
        datos = _cargar(ruta)
    except Exception as exc:
        return {"ok": False, "errores": ["no se pudo leer la receta: %s" % exc], "avisos": [], "pasos": 0}

    for clave in _REQ_RECETA:
        if clave not in datos:
            errores.append("falta el campo obligatorio '%s'" % clave)

    pasos = datos.get("pasos") or []
    if not isinstance(pasos, list) or not pasos:
        errores.append("'pasos' debe ser una lista con al menos un paso")
        pasos = []

    idx = _indice_skills()
    for i, paso in enumerate(pasos, 1):
        if not isinstance(paso, dict):
            errores.append("el paso %d no es un bloque de claves" % i)
            continue
        for clave in _REQ_PASO:
            if clave not in paso:
                errores.append("paso %d: falta '%s'" % (i, clave))
        skill = str(paso.get("skill", "")).lower().strip()
        if skill and skill not in idx:
            parecidas = [n for n in idx if skill in n][:3]
            errores.append("paso %d: la skill '%s' no existe%s" % (
                i, skill, (" — quizas: " + ", ".join(parecidas)) if parecidas else ""))
        if "cmd" not in paso:
            avisos.append("paso %d: sin 'cmd' — se ejecutara como paso declarativo (sin efecto)" % i)

    try:
        techo = int(str(datos.get("techo_tokens", "0")))
        if techo <= 0:
            errores.append("'techo_tokens' debe ser mayor a 0")
        elif techo > 2000:
            avisos.append("techo_tokens=%d es alto: la memoria activa ya inyecta ~2.192 tokens por turno" % techo)
    except ValueError:
        errores.append("'techo_tokens' debe ser un numero entero")

    return {"ok": not errores, "errores": errores, "avisos": avisos, "pasos": len(pasos),
            "skills_en_indice": len(idx), "datos": datos}


# ---------------------------------------------------------------- gate
def _sustituir(cmd, params):
    """Reemplaza {{nombre}} por el valor recibido. Un placeholder sin valor aborta la receta.

    `{{pipeline}}` se resuelve desde KF_PIPELINE_CMD (config del tenant), nunca
    desde una ruta del autor.
    """
    params = dict(params or {})
    if "pipeline" not in params and os.environ.get("KF_PIPELINE_CMD"):
        params["pipeline"] = os.environ["KF_PIPELINE_CMD"].strip()
    faltantes = set(re.findall(r"\{\{(\w+)\}\}", str(cmd or "")))
    sin_valor = [f for f in faltantes if f not in params]
    if sin_valor:
        raise SystemExit("el paso usa parametros sin valor: " + ", ".join(sorted(sin_valor)))
    salida = str(cmd or "")
    for k, v in params.items():
        salida = salida.replace("{{%s}}" % k, str(v))
    return salida

def _evaluar_gate(gate, rc, salida, evidencia):
    g = str(gate or "").lower()
    if g in ("vacio", "vacío", "empty"):
        return (salida.strip() == ""), "salida_vacia=%s" % (salida.strip() == "")
    if g in ("rc=0", "rc == 0", "exit 0"):
        return rc == 0, "rc=%d" % rc
    if g in ("rc!=0", "rc != 0"):
        return rc != 0, "rc=%d" % rc
    if g.startswith("existe:"):
        ruta = gate.split(":", 1)[1].strip()
        return os.path.exists(ruta), "existe=%s" % os.path.exists(ruta)
    if g.startswith("regex:"):
        patron = gate.split(":", 1)[1].strip()
        return re.search(patron, salida) is not None, "regex=%s" % patron
    if g.startswith("contiene:"):
        texto = gate.split(":", 1)[1].strip()
        return texto.lower() in salida.lower(), "contiene=%s" % texto
    # gate desconocido: no inventamos un veredicto, se declara no evaluable
    return None, "gate no reconocido: %s" % gate


# ---------------------------------------------------------------- ejecutor
def ejecutar(ruta, dry_run=False, params=None):
    v = validar(ruta)
    if not v["ok"]:
        return {"ok": False, "fase": "portero", "errores": v["errores"], "avisos": v["avisos"]}

    datos = v["datos"]
    params = params or {}
    nombre = str(datos.get("name"))
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-%03d" % (os.getpid() % 1000)
    casa = _posix(os.path.join(RUNS, "%s-%s" % (nombre, ts)))
    os.makedirs(casa, exist_ok=True)
    registro = {"receta": nombre, "ts": ts, "dry_run": dry_run, "pasos": []}

    for paso in datos.get("pasos") or []:
        pid = paso.get("id")
        skill = paso.get("skill")
        cmd = _sustituir(paso.get("cmd"), params) if paso.get("cmd") else None
        timeout = int(paso.get("timeout_s") or 300)
        base = {"id": pid, "skill": skill, "hace": paso.get("hace", "")}
        if dry_run or not cmd:
            base["estado"] = "declarativo" if not cmd else "dry-run"
            registro["pasos"].append(base)
            continue

        inicio = time.time()
        try:
            proc = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
            rc, salida = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            rc, salida = 124, "timeout de %ds" % timeout

        # la salida cruda va a DISCO, nunca al contexto (ley 6)
        archivo = _posix(os.path.join(casa, "paso-%s.log" % pid))
        with open(archivo, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(salida)

        ok_gate, detalle = _evaluar_gate(paso.get("gate"), rc, salida, archivo)
        base.update({
            "estado": "ok" if ok_gate is not False else "gate-fallido",
            "rc": rc,
            "segundos": round(time.time() - inicio, 2),
            "evidencia": archivo,
            "gate": str(paso.get("gate")),
            "gate_detalle": detalle,
        })
        if ok_gate is None:
            base["estado"] = "gate-no-evaluable"
        registro["pasos"].append(base)

        if base["estado"] == "gate-fallido":
            registro["detenido_en"] = pid
            break

    registro["ok"] = all(p["estado"] in ("ok", "dry-run", "declarativo") for p in registro["pasos"])
    with open(_posix(os.path.join(casa, "registro.json")), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(registro, ensure_ascii=False, indent=1))
    registro["casa"] = casa
    return registro



RECIPES = kf_paths.recipes_dir()


def _normalizar(texto):
    import unicodedata
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def match(texto, lane="default"):
    """Elige la receta que corresponde a un turno, por trigger. Sin LLM.

    Devuelve la mejor coincidencia (o None). El disparo es determinista: mismas palabras, misma
    receta. Si ninguna alcanza `min_matches`, no se dispara nada — mejor ninguna que la equivocada.
    """
    objetivo = _normalizar(texto)
    mejor, mejor_puntaje = None, 0
    for ruta in sorted(glob.glob(os.path.join(RECIPES, "*.yaml"))):
        try:
            datos = _cargar(ruta)
        except Exception:
            continue
        trig = datos.get("trigger") or {}
        if str(trig.get("lane") or "default") not in (lane, "any", ""):
            continue
        claves = [str(k).lower() for k in (trig.get("keywords") or [])]
        minimo = int(trig.get("min_matches") or 1)
        hits = [k for k in claves if _normalizar(k) in objetivo]
        if len(hits) >= max(1, minimo) and len(hits) > mejor_puntaje:
            mejor, mejor_puntaje = (ruta, datos.get("name"), hits, len(datos.get("pasos") or [])), len(hits)
    if not mejor:
        return None
    ruta, nombre, hits, npasos = mejor
    return {"receta": nombre, "archivo": ruta, "matches": hits, "pasos": npasos}

def main():
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    params = {}
    for arg in sys.argv[1:]:
        if arg.startswith("--param"):
            continue
        if "=" in arg and "--param" in sys.argv:
            k, val = arg.split("=", 1)
            params[k] = val
    if "--match" in sys.argv:
        texto = ""
        if "--match" in sys.argv:
            i = sys.argv.index("--match")
            if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith("--"):
                texto = sys.argv[i + 1]
        m = match(texto)
        if "--json" in flags:
            print(json.dumps(m or {}, ensure_ascii=False, indent=1))
        elif m:
            print("RECETA: %s (%d pasos) por %s" % (m["receta"], m["pasos"], ", ".join(m["matches"])))
            print("  archivo: " + m["archivo"])
        else:
            print("sin receta para este turno")
        return 0 if m else 1

    if not argv:
        print("uso: recipe_tool.py <receta.yaml> [--run] [--dry-run] [--json]")
        return 2
    ruta = argv[0]
    if "--run" in flags:
        res = ejecutar(ruta, dry_run="--dry-run" in flags, params=params)
        if "--json" in flags:
            print(json.dumps(res, ensure_ascii=False, indent=1))
            return 0 if res.get("ok") else 1
        print(("OK " if res.get("ok") else "FALLO ") + res.get("fase", "ejecucion"))
        for e in res.get("errores", []):
            print("  ERROR  " + e)
        for p in res.get("pasos", []):
            print("  paso %-3s %-28s %-18s %ss  evidencia=%s" % (
                p.get("id"), p.get("skill"), p.get("estado"), p.get("segundos", "-"), p.get("evidencia", "-")))
        if res.get("casa"):
            print("  registro: " + _posix(os.path.join(res["casa"], "registro.json")))
        return 0 if res.get("ok") else 1

    v = validar(ruta)
    if "--json" in flags:
        print(json.dumps({k: v[k] for k in ("ok", "errores", "avisos", "pasos")}, ensure_ascii=False, indent=1))
    else:
        print(("VALIDADA" if v["ok"] else "RECHAZADA") + " | pasos: %s" % v["pasos"])
        for e in v["errores"]:
            print("  ERROR  " + e)
        for a in v["avisos"]:
            print("  aviso  " + a)
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
