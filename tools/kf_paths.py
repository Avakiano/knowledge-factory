# -*- coding: utf-8 -*-
"""kf_paths.py — resolvedor unico de paths de knowledge-factory (multitenant).

Cero rutas del autor: TODO se resuelve desde variables de entorno o desde la
ubicacion del propio modulo. Si no se configura nada, los archivos van a un
subdirectorio del home del usuario (KF_HOME, default ~/.hermes/knowledge-factory).

Precedencia (de mayor a menor):

    KF_STORE_DIR  >  KF_FLAG_DIR  >  KF_FLAGS_DIR  >  <KF_HOME>/flags
    KF_RECIPES_PATH > KF_RECETARIO_PATH (legacy alias) > <modulo>/recipe_tool.py | <raiz>/tools/recipe_tool.py
    KF_PLUGIN_PATH > directorio que contiene el plugin (derivado del modulo)
    KF_HERMES_BIN  >  "hermes" (PATH)
    KF_CRON_JOBS   >  <KF_HOME>/cron/jobs.json

Todas las demas rutas (ledger, store externo, skills, runs, recetas, wiki) tienen un
default relativo al home del usuario o al arbol del modulo. Importa este modulo
y llama a sus funciones; no reconstruir paths a mano en los demas archivos.
"""
from __future__ import annotations

import os
import sys

_MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_MODULE_DIR)


def _limpio(nombre: str) -> str:
    return (os.environ.get(nombre) or "").strip()


def home() -> str:
    """Raiz privada del tenant. Default: ~/.knowledge-factory (o cwd si no hay home)."""
    v = _limpio("KF_HOME")
    if v:
        return os.path.abspath(v)
    try:
        base = os.path.expanduser("~")
    except Exception:
        base = os.getcwd()
    if not base or base == "~":
        base = os.getcwd()
    return os.path.join(base, ".hermes", "knowledge-factory")


def _primero(nombres):
    for nombre in nombres:
        v = _limpio(nombre)
        if v:
            return os.path.abspath(v)
    return ""


def _existe_alguno(candidatos):
    for c in candidatos:
        if c and os.path.exists(c):
            return c
    return ""


def flag_dir() -> str:
    """Directorio de banderas (KF_STORE_DIR > KF_FLAG_DIR > KF_FLAGS_DIR > default)."""
    v = _primero(("KF_STORE_DIR", "KF_FLAG_DIR", "KF_FLAGS_DIR"))
    return v or os.path.join(home(), "flags")


def store_dir() -> str:
    """Alias semantico de flag_dir() para el resolvedor unico."""
    return flag_dir()


def which_flag_var() -> str:
    """Nombre de la variable que gano la resolucion ('' si fue el default)."""
    for var in ("KF_STORE_DIR", "KF_FLAG_DIR", "KF_FLAGS_DIR"):
        if _limpio(var):
            return var
    return ""


def ledger_path() -> str:
    """Ledger append-only del curador. Default: junto a las banderas."""
    v = _limpio("KF_LEDGER")
    return os.path.abspath(v) if v else os.path.join(flag_dir(), "_curator_ledger.jsonl")


def external_store_dir() -> str:
    """Repo del store externo del tenant (solo si elige ese backend)."""
    v = _limpio("KF_EXTERNAL_STORE_DIR")
    return os.path.abspath(v) if v else os.path.join(home(), "external-store")


def skills_dir() -> str:
    """Arbol de skills que el curador puede parchear."""
    v = _limpio("KF_SKILLS_DIR")
    return os.path.abspath(v) if v else os.path.join(home(), "skills")


def wiki_dir() -> str:
    """Raiz de la wiki de archivos (backend wiki / llm-wiki)."""
    v = _primero(("KF_KNOWLEDGE_STORE", "KF_WIKI_DIR"))
    return v or os.path.join(home(), "wiki")


def runs_dir() -> str:
    v = _limpio("KF_RUNS_DIR")
    return os.path.abspath(v) if v else os.path.join(home(), "runs")


def recipe_tool_path() -> str:
    """Recipe tool path: KF_RECIPES_PATH canonical, KF_RECETARIO_PATH legacy."""
    v = _primero(("KF_RECIPES_PATH", "KF_RECETARIO_PATH"))
    if v:
        return os.path.abspath(v)
    encontrado = _existe_alguno((
        os.path.join(_MODULE_DIR, "recipe_tool.py"),
        os.path.join(_ROOT, "tools", "recipe_tool.py"),
        os.path.join(_MODULE_DIR, "tools", "recipe_tool.py"),
        os.path.join(os.getcwd(), "tools", "recipe_tool.py"),
    ))
    return encontrado or os.path.join(_MODULE_DIR, "recipe_tool.py")


def plugin_path() -> str:
    """Directorio del plugin: KF_PLUGIN_PATH o derivado de la ubicacion del modulo."""
    v = _limpio("KF_PLUGIN_PATH")
    if v:
        return os.path.abspath(v)
    for candidato in (_MODULE_DIR, _ROOT, os.path.dirname(_ROOT)):
        if os.path.isfile(os.path.join(candidato, "__init__.py")) or \
           os.path.isfile(os.path.join(candidato, "plugin.yaml")):
            # Si el modulo vive en tools/, preferir el subdir plugin/ del repo.
            if os.path.isfile(os.path.join(candidato, "plugin", "__init__.py")):
                return os.path.join(candidato, "plugin")
            return candidato
    return _ROOT


def recipes_dir() -> str:
    v = _limpio("KF_RECIPES_DIR")
    if v:
        return os.path.abspath(v)
    encontrado = _existe_alguno((
        os.path.join(_ROOT, "recipes"),
        os.path.join(plugin_path(), "recipes"),
        os.path.join(os.getcwd(), "recipes"),
    ))
    return encontrado or os.path.join(_ROOT, "recipes")


def scripts_dir() -> str:
    v = _limpio("KF_SCRIPTS_DIR")
    if v:
        return os.path.abspath(v)
    return _existe_alguno((os.path.join(_ROOT, "scripts"),)) or os.path.join(_ROOT, "scripts")


def tools_dir() -> str:
    v = _limpio("KF_TOOLS_DIR")
    return os.path.abspath(v) if v else _MODULE_DIR


def hermes_bin() -> str:
    """Binario de Hermes: KF_HERMES_BIN o 'hermes' resuelto por PATH."""
    return _limpio("KF_HERMES_BIN") or "hermes"


def python_bin() -> str:
    return _limpio("KF_PYTHON") or sys.executable


def cron_jobs() -> str:
    """Registro global de crons, independiente del perfil desde el que se corra."""
    v = _limpio("KF_CRON_JOBS")
    return os.path.abspath(v) if v else os.path.join(home(), "cron", "jobs.json")


def resumen() -> dict:
    return {
        "home": home(),
        "flag_dir": flag_dir(),
        "flag_var": which_flag_var(),
        "ledger": ledger_path(),
        "external_store": external_store_dir(),
        "skills": skills_dir(),
        "wiki": wiki_dir(),
        "runs": runs_dir(),
        "recipe_tool": recipe_tool_path(),
        "plugin": plugin_path(),
        "recipes": recipes_dir(),
        "scripts": scripts_dir(),
        "tools": tools_dir(),
        "hermes": hermes_bin(),
        "cron_jobs": cron_jobs(),
    }
