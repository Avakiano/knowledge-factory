# -*- coding: utf-8 -*-
"""Config multitenant: las piezas apuntan AL MISMO lugar, sin rutas del autor.

Cada chequeo corre en un subproceso con env controlada (se limpia TODO KF_*/HERMES_*)
para que los valores import-time se lean de la env real. Los directorios son
tempdirs: el resolvedor devuelve paths, los tests no escriben fuera de ellos.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
TOOLS = os.path.join(REPO, "tools")
SCRIPTS = os.path.join(REPO, "scripts")
PLUGIN_INIT = os.path.join(REPO, "__init__.py")

PROBE = r'''
import os, sys, json, importlib.util
sys.path.insert(0, r"%s")
import kf_paths, kf_store
spec = importlib.util.spec_from_file_location("kf_plugin", r"%s")
pl = importlib.util.module_from_spec(spec); spec.loader.exec_module(pl)
import flag_knowledge as fk
import curator as cur
out = {
    "plugin": pl._flag_dir(),
    "plugin_recipe_tool": pl.RECIPE_TOOL,
    "plugin_path": pl.KF_PLUGIN_PATH,
    "hook_on": pl._hook_enabled(),
    "profiles": pl._profiles(),
    "rule": pl._rule_text(),
    "motivo": pl._rule_motivo(),
    "fk_store": fk.STORE,
    "fk_cold": os.path.dirname(fk._path()),
    "cur_external_store": cur.EXTERNAL_STORE,
    "cur_ledger": cur.LEDGER,
    "cur_skills": cur.SKILLS_DIR,
    "kp_flag": kf_paths.flag_dir(),
    "kp_which": kf_paths.which_flag_var(),
    "kp_home": kf_paths.home(),
    "kp_recipe_tool": kf_paths.recipe_tool_path(),
    "kp_recipes": kf_paths.recipes_dir(),
    "kp_cron": kf_paths.cron_jobs(),
    "backend": kf_store.normalizar_backend(os.environ.get("KF_KNOWLEDGE_BACKEND") or kf_store.EXTERNAL_BACKEND),
    "backend_wiki": kf_store.normalizar_backend("markdown"),
    "store_external": kf_store.build_store(kf_store.EXTERNAL_BACKEND).root,
    "store_wiki": kf_store.build_store("wiki").root,
}
sys.path.insert(0, r"%s")
import doctor as dr
import install as ins
out["doctor"] = dr.FLAGS
out["install"] = ins.FLAGS
print(json.dumps(out))
''' % (TOOLS, PLUGIN_INIT, SCRIPTS)


def probe(env):
    """Subproceso limpio: sin KF_* heredados del runner que lance la suite."""
    e = {k: v for k, v in os.environ.items() if not k.startswith("KF_")
         and not k.startswith("HERMES_")}
    e.update(env)
    r = subprocess.run([PY, "-c", PROBE], capture_output=True, text=True,
                       errors="replace", env=e, timeout=120)
    if r.returncode != 0:
        raise AssertionError("probe fallo: " + (r.stderr or r.stdout)[-800:])
    return json.loads(r.stdout)


class Resolucion(unittest.TestCase):
    def test_default_es_subdirectorio_flags_bajo_kf_home(self):
        with tempfile.TemporaryDirectory() as d:
            out = probe({"KF_HOME": d})
            self.assertEqual(os.path.normpath(out["kp_flag"]),
                             os.path.normpath(os.path.join(d, "flags")))
            self.assertEqual(os.path.normpath(out["plugin"]), os.path.normpath(out["kp_flag"]))
            self.assertEqual(out["kp_which"], "")

    def test_kf_store_dir_es_la_variable_canonica(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as a, \
                tempfile.TemporaryDirectory() as b, tempfile.TemporaryDirectory() as c:
            out = probe({"KF_HOME": home, "KF_STORE_DIR": a,
                         "KF_FLAG_DIR": b, "KF_FLAGS_DIR": c})
            self.assertEqual(out["kp_flag"], os.path.abspath(a))
            self.assertEqual(out["kp_which"], "KF_STORE_DIR")

    def test_alias_heredados_se_aceptan_con_precedencia(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            out = probe({"KF_FLAGS_DIR": a})
            self.assertEqual(out["kp_flag"], os.path.abspath(a))
            self.assertEqual(out["kp_which"], "KF_FLAGS_DIR")
            out = probe({"KF_FLAG_DIR": a, "KF_FLAGS_DIR": b})
            self.assertEqual(out["kp_flag"], os.path.abspath(a))
            self.assertEqual(out["kp_which"], "KF_FLAG_DIR")

    def test_recipe_tool_y_plugin_derivados_del_modulo(self):
        with tempfile.TemporaryDirectory() as home:
            out = probe({"KF_HOME": home})
            self.assertEqual(os.path.normcase(os.path.abspath(out["plugin_path"])),
                             os.path.normcase(REPO))
            self.assertTrue(os.path.isfile(out["plugin_recipe_tool"]), out["plugin_recipe_tool"])
            self.assertTrue(os.path.isfile(out["kp_recipe_tool"]), out["kp_recipe_tool"])
            self.assertIn(os.path.normcase(REPO), os.path.normcase(out["kp_recipe_tool"]))


class Paridad(unittest.TestCase):
    def _assert_paridad(self, env):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as d:
            out = probe(dict(env, KF_HOME=home, KF_STORE_DIR=d))
            objetivo = os.path.normcase(os.path.abspath(d))
            for k in ("plugin", "fk_store", "fk_cold", "doctor", "install", "kp_flag"):
                self.assertEqual(os.path.normcase(os.path.abspath(out[k])), objetivo, k)
            self.assertEqual(os.path.normcase(os.path.abspath(out["cur_ledger"])),
                             os.path.normcase(os.path.join(objetivo, "_curator_ledger.jsonl")))
            return out

    def test_cuatro_piezas_con_kf_store_dir(self):
        self._assert_paridad({})

    def test_cuatro_piezas_con_alias(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as d:
            out = probe({"KF_HOME": home, "KF_FLAGS_DIR": d})
            objetivo = os.path.normcase(os.path.abspath(d))
            for k in ("plugin", "fk_store", "fk_cold", "doctor", "install", "kp_flag"):
                self.assertEqual(os.path.normcase(os.path.abspath(out[k])), objetivo, k)

    def test_backends_y_raices_configurables(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as store:
            out = probe({"KF_HOME": home, "KF_KNOWLEDGE_STORE": store,
                         "KF_KNOWLEDGE_BACKEND": "wiki"})
            self.assertEqual(out["backend"], "wiki")
            self.assertEqual(out["backend_wiki"], "wiki")
            # Un unico KF_KNOWLEDGE_STORE gobierna ambos backends: es el
            # contrato del adapter (evita dos variables que puedan divergir).
            self.assertEqual(os.path.normcase(out["store_external"]), os.path.normcase(store))
            self.assertEqual(os.path.normcase(out["store_wiki"]), os.path.normcase(store))


class HardRule(unittest.TestCase):
    def test_texto_motivo_perfiles_y_apagado(self):
        with tempfile.TemporaryDirectory() as home:
            base = probe({"KF_HOME": home})
            self.assertTrue(base["hook_on"])
            self.assertEqual(base["profiles"], ["default"])
            out = probe({"KF_HOME": home, "KF_HOOK_ENABLED": "0",
                         "KF_PROFILES": "default, worker", "KF_RULE_TEXT": "regla\\npropia",
                         "KF_RULE_MOTIVO": "motivo del tenant"})
            self.assertFalse(out["hook_on"])
            self.assertEqual(out["profiles"], ["default", "worker"])
            self.assertEqual(out["rule"], "regla\npropia")
            self.assertEqual(out["motivo"], "motivo del tenant")

    def test_reason_canonical_precede_y_alias_silencioso(self):
        with tempfile.TemporaryDirectory() as home:
            base = probe({"KF_HOME": home})
            self.assertEqual(base["motivo"], "tenant default")
            alias = probe({"KF_HOME": home, "KF_RULE_MOTIVO": "alias value"})
            self.assertEqual(alias["motivo"], "alias value")
            canon = probe({"KF_HOME": home, "KF_RULE_MOTIVO": "alias value",
                           "KF_RULE_REASON": "canonical value"})
            self.assertEqual(canon["motivo"], "canonical value")

    def test_recipe_tool_path_canonical_y_alias(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as d:
            canon = os.path.join(d, "canon.py")
            alias = os.path.join(d, "alias.py")
            for p in (canon, alias):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("# stub\n")
            out = probe({"KF_HOME": home, "KF_RECIPES_PATH": canon,
                         "KF_RECETARIO_PATH": alias})
            self.assertEqual(os.path.normcase(out["kp_recipe_tool"]), os.path.normcase(canon))
            self.assertEqual(os.path.normcase(out["plugin_recipe_tool"]), os.path.normcase(canon))
            out = probe({"KF_HOME": home, "KF_RECETARIO_PATH": alias})
            self.assertEqual(os.path.normcase(out["kp_recipe_tool"]), os.path.normcase(alias))
            self.assertEqual(os.path.normcase(out["plugin_recipe_tool"]), os.path.normcase(alias))


class SinRutasDelAutor(unittest.TestCase):
    def test_codigo_y_manifiesto_sin_rutas_del_autor(self):
        archivos = [PLUGIN_INIT, os.path.join(REPO, "plugin", "__init__.py"),
                    os.path.join(REPO, "Makefile"), os.path.join(REPO, "plugin.yaml"),
                    os.path.join(REPO, "plugin", "plugin.yaml")]
        for d in (TOOLS, SCRIPTS):
            archivos += [os.path.join(d, n) for n in os.listdir(d) if n.endswith(".py")]
        for p in archivos:
            with open(p, encoding="utf-8") as fh:
                src = fh.read()
            for marker in ("C:" + "/Hermes", "C:" + chr(92) + "Hermes",
                           "C:" + chr(92) * 2 + "Hermes"):
                self.assertNotIn(marker, src, p)


if __name__ == "__main__":
    unittest.main(verbosity=2)
