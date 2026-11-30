
"""Regresion de los 5 bugs del review de codigo (28-nov-2026)."""
import tests  # noqa: F401 — aislamiento de la suite
import importlib, json, os, sys, tempfile, unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "tools"))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import flag_knowledge as fk
import curator as cu


class TestFiltroDeBanderas(unittest.TestCase):
    def test_solo_archivos_de_mes_son_banderas(self):
        self.assertTrue(fk._es_bandera("2026-11.jsonl"))
        self.assertFalse(fk._es_bandera("_curator_ledger.jsonl"))
        self.assertFalse(fk._es_bandera("inyecciones-2026-11.jsonl"))
        self.assertFalse(fk._es_bandera("notas.jsonl"))

    def test_load_no_cuenta_ledger_ni_inyecciones(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "2026-11.jsonl"), "w", encoding="utf-8").write(
                json.dumps({"ts": "2026-11-28T10:00:00", "status": "open", "deficit": "x"}) + chr(10))
            open(os.path.join(d, "_curator_ledger.jsonl"), "w", encoding="utf-8").write(
                json.dumps({"ts": "2026-11-28T10:00:00", "accion": "write_page"}) + chr(10))
            open(os.path.join(d, "inyecciones-2026-11.jsonl"), "w", encoding="utf-8").write(
                json.dumps({"ts": "2026-11-28T10:00:00"}) + chr(10))
            viejo = fk.STORE
            fk.STORE = d
            try:
                self.assertEqual(len(fk.load(30)), 1)
            finally:
                fk.STORE = viejo


class TestVariableDeEntorno(unittest.TestCase):
    def test_acepta_el_nombre_documentado_y_el_alias(self):
        src = open(os.path.join(TOOLS, "flag_knowledge.py"), encoding="utf-8").read()
        self.assertIn("KF_FLAG_DIR", src)
        self.assertIn("KF_FLAGS_DIR", src)


class TestUnaSolaImplementacion(unittest.TestCase):
    def test_mark_resolved_delega(self):
        self.assertIs(cu._marcar_resuelta, cu.marcar_resuelta)
        self.assertEqual(cu.mark_resolved("2026-11-28T00:00:00"), cu.marcar_resuelta("2026-11-28T00:00:00"))

    def test_cierra_con_destino_y_sin_tocar_el_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            ts = "2026-11-28T11:11:11"
            band = os.path.join(d, "2026-11.jsonl")
            open(band, "w", encoding="utf-8").write(
                json.dumps({"ts": ts, "status": "open", "deficit": "algo"}) + chr(10))
            ledger = os.path.join(d, "_curator_ledger.jsonl")
            open(ledger, "w", encoding="utf-8").write(json.dumps({"accion": "write_page"}) + chr(10))
            antes = open(ledger, encoding="utf-8").read()
            viejo = fk.STORE
            fk.STORE = d
            try:
                self.assertEqual(cu.marcar_resuelta(ts, "pagina: x.md"), 1)
            finally:
                fk.STORE = viejo
            rec = json.loads(open(band, encoding="utf-8").read().splitlines()[0])
            self.assertEqual(rec["status"], "resolved")
            self.assertEqual(rec["resolved_destino"], "pagina: x.md")
            self.assertIn("resolved_ts", rec)
            self.assertEqual(open(ledger, encoding="utf-8").read(), antes)


class TestPortabilidad(unittest.TestCase):
    def test_no_hay_ruta_hardcodeada_de_windows(self):
        src = open(os.path.join(TOOLS, "curator.py"), encoding="utf-8").read()
        self.assertNotIn('sys.path.insert(0, r"C:\\Hermes', src)
        self.assertIn("os.path.abspath(__file__)", src)


class TestSinkDesacoplado(unittest.TestCase):
    def test_markdown_no_publica_en_store_externo(self):
        viejo = cu.KF_DOMAIN_SINK
        cu.KF_DOMAIN_SINK = "markdown"
        try:
            carpeta, publicar = cu._sink()
            self.assertFalse(publicar)
            self.assertEqual(carpeta, cu.KF_KNOWLEDGE_DIR)
        finally:
            cu.KF_DOMAIN_SINK = viejo

    def test_sink_desconocido_falla_cerrado(self):
        viejo = cu.KF_DOMAIN_SINK
        cu.KF_DOMAIN_SINK = "postgres"
        try:
            self.assertIn("error", cu.apply_plan([{"flag_ts": "x"}])[0])
        finally:
            cu.KF_DOMAIN_SINK = viejo
