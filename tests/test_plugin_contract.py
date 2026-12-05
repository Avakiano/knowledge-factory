# -*- coding: utf-8 -*-
"""Regresion del contrato de resultados de las tools del plugin knowledge-factory.

Causa raiz documentada (nov 2026): register() registraba `flag_knowledge` con el handler
crudo, que devuelve un dict. El runtime de Hermes rechaza un handler cuyo resultado no es
un tipo soportado (str): "Tool handler returned unsupported result type: dict" y la bandera
nunca se escribe. Los otros tres handlers (knowledge_flags, knowledge_curate_plan,
knowledge_resolve) se envuelven con _as_text, que serializa dict -> JSON str.

Un handler REGISTRADO debe devolver, si no str, un str. Este test registra las 4 tools en
un ctx de mentira y llama cada handler con datos reales, fallando si alguno devuelve dict.
"""
import tests  # noqa: F401 — aislamiento de la suite
import json
import os
import sys
import tempfile
import unittest


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_INIT = os.path.join(REPO, "__init__.py")

import importlib.util  # noqa: E402
# El contrato se prueba contra el CODIGO VERSIONADO del repo. Nunca se importa la
# copia viva del autor fuera del repo: en CI no existe y en local podria
# ser distinta del commit que se esta verificando.
_SPEC = importlib.util.spec_from_file_location("kf_plugin", PLUGIN_INIT)
kf_plugin = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(kf_plugin)


class _CaptureCtx:
    """Mismo shape de registro que usa Hermes; captura tools y handlers."""

    def __init__(self):
        self.tools = {}

    def register_tool(self, name, **kw):
        self.tools[name] = kw["handler"]

    def register_hook(self, name, fn):
        pass


class TestContractoResultado(unittest.TestCase):
    def setUp(self):
        self._old_dir = os.environ.pop("KF_STORE_DIR", None)
        self.tmp = tempfile.mkdtemp(prefix="kf_contract_")
        os.environ["KF_STORE_DIR"] = self.tmp
        self.ctx = _CaptureCtx()
        kf_plugin.register(self.ctx)

    def tearDown(self):
        if self._old_dir is not None:
            os.environ["KF_STORE_DIR"] = self._old_dir
        else:
            os.environ.pop("KF_STORE_DIR", None)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_registra_las_cuatro_tools(self):
        for name in ("flag_knowledge", "knowledge_flags",
                     "knowledge_curate_plan", "knowledge_resolve"):
            self.assertIn(name, self.ctx.tools)

    def test_flag_knowledge_handler_devuelve_str(self):
        res = self.ctx.tools["flag_knowledge"](
            {"deficit": "bandera de prueba: faltan docs de saldo HTS",
             "kind": "gap", "suggest": "pagina en dominio/hedera", "agent": "test"})
        self.assertIsInstance(res, str,
            "el handler registrado devolvio dict: el runtime de Hermes lo rechaza")
        d = json.loads(res)  # debe ser JSON valido, con success
        self.assertTrue(d["success"])
        self.assertEqual(d["kind"], "gap")

    def test_los_cuatro_handlers_devuelven_str(self):
        self.assertIsInstance(self.ctx.tools["knowledge_flags"]({"days": 30}), str)
        self.assertIsInstance(self.ctx.tools["knowledge_curate_plan"]({"days": 7}), str)
        self.assertIsInstance(self.ctx.tools["knowledge_resolve"]({"ts": []}), str)

    def test_bandera_prueba_se_escribe_y_se_resuelve(self):
        # levanta bandera de prueba
        res = json.loads(self.ctx.tools["flag_knowledge"](
            {"deficit": "test e2e contracto: ping de bandera", "kind": "gap"}))
        self.assertTrue(res["success"])
        path = os.path.join(self.tmp, __import__("datetime").datetime.now().strftime("%Y-%m") + ".jsonl")
        self.assertTrue(os.path.isfile(path))
        recs = [json.loads(l) for l in open(path, encoding="utf-8")]
        abiertas = [r for r in recs if r["status"] == "open" and r["deficit"] == "test e2e contracto: ping de bandera"]
        self.assertEqual(len(abiertas), 1)
        # y se puede cerrar (knowledge_resolve es lo que usa el curador)
        res2 = json.loads(self.ctx.tools["knowledge_resolve"](
            {"ts": [abiertas[0]["ts"]], "motivo": "test", "destino": "test"}))
        self.assertEqual(res2["resolved"], 1)


class TestHardRuleMultitenant(unittest.TestCase):
    """El HARD RULE es configuracion del tenant, no un carril horneado."""

    _VARS = ("KF_RULE_TEXT", "KF_RULE_REASON", "KF_RULE_MOTIVO", "KF_PROFILES", "KF_HOOK_ENABLED",
             "KF_STORE_DIR", "HERMES_PROFILE")

    def setUp(self):
        self._old = {v: os.environ.get(v) for v in self._VARS}
        self.tmp = tempfile.mkdtemp(prefix="kf_hook_")
        os.environ["KF_STORE_DIR"] = self.tmp
        os.environ.pop("HERMES_PROFILE", None)

    def tearDown(self):
        import shutil
        for v, old in self._old.items():
            if old is None:
                os.environ.pop(v, None)
            else:
                os.environ[v] = old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_texto_por_default_y_texto_custom(self):
        # El default se prueba SIN override: si el operador tiene KF_RULE_TEXT
        # exportada (es configuracion de tenant, no del test), el entorno del que
        # corre no puede decidir el resultado. setUp solo guarda y restaura; aca
        # se limpia explicitamente para aislar el caso "texto por default".
        os.environ.pop("KF_RULE_TEXT", None)
        res = kf_plugin._on_pre_llm()
        self.assertIn(kf_plugin.DEFAULT_RULE_TEXT, res["context"])
        os.environ["KF_RULE_TEXT"] = "Regla\\ndel tenant"
        res = kf_plugin._on_pre_llm()
        self.assertTrue(res["context"].startswith("Regla\ndel tenant"))
        self.assertNotIn(kf_plugin.DEFAULT_RULE_TEXT, res["context"])

    def test_motivo_configurable_queda_en_el_log_de_inyeccion(self):
        os.environ["KF_RULE_MOTIVO"] = "motivo del tenant"
        kf_plugin._on_pre_llm()
        import glob
        filas = []
        for p in glob.glob(os.path.join(self.tmp, "inyecciones-*.jsonl")):
            filas += [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        self.assertTrue(filas)
        self.assertEqual(filas[-1]["motivo"], "motivo del tenant")

    def test_reason_canonical_gana_al_alias_en_el_log(self):
        os.environ["KF_RULE_MOTIVO"] = "alias value"
        os.environ["KF_RULE_REASON"] = "canonical value"
        kf_plugin._on_pre_llm()
        import glob
        filas = []
        for p in glob.glob(os.path.join(self.tmp, "inyecciones-*.jsonl")):
            filas += [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        self.assertEqual(filas[-1]["motivo"], "canonical value")

    def test_kf_profiles_reemplaza_la_deteccion_del_carril_coo(self):
        os.environ["KF_PROFILES"] = "ops,Default"
        self.assertIsNotNone(kf_plugin._on_pre_llm(profile="default"))
        self.assertIsNone(kf_plugin._on_pre_llm(profile="worker"))
        self.assertIsNotNone(kf_plugin._on_pre_llm(profile="OPS"))
        os.environ["KF_PROFILES"] = "*"
        self.assertIsNotNone(kf_plugin._on_pre_llm(profile="cualquiera"))

    def test_kf_hook_enabled_0_apaga_la_inyeccion(self):
        os.environ["KF_HOOK_ENABLED"] = "0"
        self.assertIsNone(kf_plugin._on_pre_llm())
        os.environ["KF_HOOK_ENABLED"] = "1"
        self.assertIsNotNone(kf_plugin._on_pre_llm())

    def test_hook_registrado_es_el_inyector_unico(self):
        class Ctx(_CaptureCtx):
            def __init__(self):
                super().__init__()
                self.hooks = {}

            def register_hook(self, name, fn):
                self.hooks[name] = fn

        ctx = Ctx()
        kf_plugin.register(ctx)
        self.assertEqual(ctx.hooks["pre_llm_call"].__name__, "_on_pre_llm")


if __name__ == "__main__":
    unittest.main(verbosity=2)
