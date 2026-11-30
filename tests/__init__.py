# -*- coding: utf-8 -*-
"""Aislamiento de la suite: nada depende de rutas del autor.

Se ejecuta ANTES de que los tests importen plugin/tools/scripts, asi que todos
los valores import-time (STORE, LEDGER, EXTERNAL_STORE, SKILLS_DIR, RUNS, RECIPES) se
congelan sobre directorios temporales. Si el runner ya definio KF_*, se respeta.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile

_SUITE_TMP = tempfile.mkdtemp(prefix="kf-suite-")
atexit.register(shutil.rmtree, _SUITE_TMP, ignore_errors=True)

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HOME = os.path.join(_SUITE_TMP, "home")

os.environ.setdefault("KF_HOME", _HOME)
os.environ.setdefault("KF_STORE_DIR", os.path.join(_SUITE_TMP, "flags"))
os.environ.setdefault("KF_SKILLS_DIR", os.path.join(_SUITE_TMP, "skills"))
os.environ.setdefault("KF_RUNS_DIR", os.path.join(_SUITE_TMP, "runs"))
os.environ.setdefault("KF_EXTERNAL_STORE_DIR", os.path.join(_SUITE_TMP, "external-store"))
os.environ.setdefault("KF_RECIPES_DIR", os.path.join(_REPO, "recipes"))
os.environ.setdefault("KF_CRON_JOBS", os.path.join(_SUITE_TMP, "cron", "jobs.json"))
os.environ.setdefault("KF_RECIPES_PATH", os.path.join(_REPO, "tools", "recipe_tool.py"))

# Recetas de prueba exigen skills existentes: la suite las crea en su propio
# tempdir (el workflow de CI ademas crea .ci/skills para el runner).
_SKILLS = ("demo-skill", "session-close", "knowledge-flagging", "opencode",
           "code-review", "delegated-work-verification", "find-skills")
for _nombre in _SKILLS:
    _dir = os.path.join(os.environ["KF_SKILLS_DIR"], _nombre)
    os.makedirs(_dir, exist_ok=True)
    _skill = os.path.join(_dir, "SKILL.md")
    if not os.path.isfile(_skill):
        with open(_skill, "w", encoding="utf-8", newline="\n") as _fh:
            _fh.write("---\nname: %s\ndescription: fixture de prueba\n---\n# %s\n"
                      % (_nombre, _nombre))

os.makedirs(os.environ["KF_EXTERNAL_STORE_DIR"], exist_ok=True)
os.makedirs(os.path.join(os.environ["KF_EXTERNAL_STORE_DIR"], "pages"), exist_ok=True)
os.makedirs(os.environ["KF_RUNS_DIR"], exist_ok=True)
