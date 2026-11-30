# -*- coding: utf-8 -*-
"""KF-05 — doctor e install sin falso negativo.

Dos regresiones del audit 29-nov:

1. `hermes cron list` es POR PERFIL: desde otro perfil el job knowledge-curator
   existe pero no aparece. doctor decia "el job no existe" e install --dry-run
   decia "crearia el cron". Ambos deben leer el registro GLOBAL jobs.json.
2. El directorio de banderas contiene ledger e inyecciones; contar todos los
   .jsonl daba "50 totales" cuando solo hay 1 bandera real (YYYY-MM.jsonl).

Marco: unittest de la stdlib; todo en tempdir, sin tocar el store real.
"""
import tests  # noqa: F401 — aislamiento de la suite
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, "scripts")


def _carga(nombre):
    """Carga scripts/<nombre>.py como modulo aislado (sin colisionar con otros tests)."""
    spec = importlib.util.spec_from_file_location(
        "kf05_" + nombre, os.path.join(SCRIPTS, nombre + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Resp:
    """Sustituto minimo de subprocess.CompletedProcess."""

    def __init__(self, rc=0, out="", err=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="kf05-")
        self.tmp = self.td.name
        self.flags = os.path.join(self.tmp, "flags")
        os.makedirs(self.flags)
        self.jobs = os.path.join(self.tmp, "jobs.json")
        self.doctor = _carga("doctor")
        self.install = _carga("install")
        # El instalador y el doctor tienen rutas de DESPLIEGUE del autor hardcodeadas.
        # La suite corre sobre el repo, no sobre esa maquina: inyectamos rutas del
        # repo y un SCRIPTS temporal para que --dry-run sea determinista en CI.
        plugin_dir = os.path.join(REPO, "plugin")
        tools_dir = os.path.join(REPO, "tools")
        self.doctor.PLUGIN = self.install.PLUGIN = plugin_dir
        self.doctor.TOOLS = self.install.TOOLS = tools_dir
        self.install.SCRIPTS = self.tmp
        with open(os.path.join(self.tmp, "knowledge-curator-nightly.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# stub de prueba\n")
        # inyectar paths aislados en AMBOS modulos
        self.doctor.FLAGS = self.install.FLAGS = self.flags
        self.doctor.CRON_JOBS = self.install.CRON_JOBS = self.jobs
        recetas = os.path.join(self.tmp, "recipes")
        os.makedirs(recetas)
        with open(os.path.join(recetas, "receta.yaml"), "w", encoding="utf-8") as fh:
            fh.write("nombre: prueba\n")
        self.doctor.RECIPES = recetas
        self.calls = []
        self.doctor._run = self.install._run = self._fake_run

    def tearDown(self):
        self.td.cleanup()

    def _fake_run(self, cmd, **kw):
        self.calls.append(cmd)
        # la regresion exacta: consultar el cron por perfil
        if "cron" in cmd and "list" in cmd:
            raise AssertionError("KF-05: se llamo `hermes cron list` (deteccion por perfil)")
        if "plugins" in cmd and "validate" in cmd:
            return Resp(0, "Validation passed.")
        if "cron" in cmd and "runs" in cmd:
            return Resp(0, "run 1: completed 2026-11-29 01:41")
        if "recipe_tool" in cmd:
            return Resp(0, '{"ok": true}')
        return Resp(0, "usage: tool --help")  # --help de herramientas

    def _jobs(self, **job):
        with open(self.jobs, "w", encoding="utf-8") as fh:
            json.dump({"jobs": [job]}, fh)

    def _fila(self, nombre):
        for fila in self.doctor.chequeos():
            if fila[0] == nombre:
                return fila
        self.fail("no existe la fila '%s'" % nombre)

    def _escribe(self, nombre, lineas):
        with open(os.path.join(self.flags, nombre), "w", encoding="utf-8") as fh:
            for _ in range(lineas):
                fh.write('{"status": "open"}\n')


class TestDoctor(Base):
    def test_cuenta_solo_banderas_reales(self):
        """1 bandera real + ledger de 50 + inyecciones de 10 => '1 totales'."""
        self._escribe("2026-11.jsonl", 1)
        self._escribe("_curator_ledger.jsonl", 50)
        self._escribe("inyecciones-2026-11.jsonl", 10)
        _, ok, detalle = self._fila("banderas legibles")
        self.assertTrue(ok)
        self.assertIn("1 totales, 1 abiertas", detalle)
        self.assertNotIn("50 totales", detalle)

    def test_cron_existente_no_dice_no_existe(self):
        self._jobs(id="test-curator-job-id", name="knowledge-curator",
                   state="enabled", enabled=True)
        chk = dict((n, (ok, d)) for n, ok, d in self.doctor.chequeos())
        self.assertNotIn("cron del curador", chk)  # no hay fila en rojo
        ok, detalle = chk["ultimo run del curador"]
        self.assertTrue(ok, detalle)
        self.assertIn("test-curator-job-id", " ".join(map(str, self.calls)))
        self.assertFalse(any("cron" in c and "list" in c for c in self.calls))

    def test_cron_pausado_no_se_confunde_con_inexistente(self):
        self._jobs(id="test-curator-job-id", name="knowledge-curator",
                   state="paused", enabled=False)
        _, ok, detalle = self._fila("cron del curador")
        self.assertFalse(ok)
        self.assertIn("PAUSADO", detalle)
        self.assertIn("test-curator-job-id", detalle)
        self.assertNotIn("no existe", detalle)


class TestInstall(Base):
    def test_crons_existentes_lee_registro_global(self):
        self._jobs(id="test-curator-job-id", name="knowledge-curator",
                   state="enabled", enabled=True)
        self.assertEqual(self.install._crons_existentes(), {"knowledge-curator"})
        # sin el job, el conjunto esta vacio (y nunca se consulta cron list)
        with open(self.jobs, "w", encoding="utf-8") as fh:
            json.dump({"jobs": []}, fh)
        self.assertEqual(self.install._crons_existentes(), set())

    def test_dry_run_no_dice_crearia_cron_ya_existente(self):
        self._jobs(id="test-curator-job-id", name="knowledge-curator",
                   state="enabled", enabled=True)
        argv, salida = sys.argv, io.StringIO()
        try:
            sys.argv = ["install.py", "--dry-run"]
            with contextlib.redirect_stdout(salida):
                rc = self.install.main()
        finally:
            sys.argv = argv
        out = salida.getvalue()
        self.assertEqual(rc, 0, out)
        self.assertIn("cron 'knowledge-curator' ya existe", out)
        self.assertNotIn("crearia el cron 'knowledge-curator'", out)
        self.assertFalse(any("cron" in c and "create" in c for c in self.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
