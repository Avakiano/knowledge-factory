# -*- coding: utf-8 -*-
"""Issue #5: la fase PLAN falla ruido y temprano cuando el sumidero no existe.

Cobertura exigida por el criterio de terminado del issue:
  (a) KF_KNOWLEDGE_STORE o KF_KNOWLEDGE_BACKEND invalido -> la corrida del CLI sale
      NON-ZERO y nombra la ruta/backend en las PRIMERAS lineas de salida (fase plan),
      sin emitir items impublicables ('OK SKILL' / 'OK PAGINA');
  (b) store valido -> comportamiento actual intacto: exit 0 y el plan JSON con los
      mismos keys de siempre.

Aislamiento (regla dura de AGENTS.md): TODO vive en tempdirs. La corrida hija corre
con KF_STORE_DIR / KF_SKILLS_DIR / KF_HOME apuntando al tempdir del test y con TODA
variable de store (BKEND/STORE/SINK/WIKI/EXTERNAL) borrada del env, asi que jamas
mira, lee ni escribe C:/Hermes/repos/gbrain-iarvis ni el store real, y nunca crea
banderas reales: la fase plan solo inspecciona y no toca el ledger.
"""
import tests  # noqa: F401 — aislamiento de la suite antes de importar codigo vivo
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import curator as cur      # noqa: E402
import kf_store            # noqa: E402

VARS_DE_STORE = ("KF_KNOWLEDGE_BACKEND", "KF_KNOWLEDGE_STORE", "KF_DOMAIN_SINK",
                 "KF_KNOWLEDGE_DIR", "KF_WIKI_DIR", "KF_EXTERNAL_STORE_DIR")
MENSAJE_ERROR = "ERROR sumidero de conocimiento invalido"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmpd = tempfile.TemporaryDirectory(prefix="kf-issue5-")
        self.addCleanup(self.tmpd.cleanup)
        self.tmp = self.tmpd.name
        self.flags = os.path.join(self.tmp, "flags")
        os.makedirs(self.flags)
        self.skills = os.path.join(self.tmp, "skills")
        os.makedirs(self.skills)

    def _env(self, **extra):
        """env del hijo: determinista, sin ninguna KF_KNOWLEDGE_* heredada."""
        env = dict(os.environ)
        for var in VARS_DE_STORE:
            env.pop(var, None)
        env["KF_STORE_DIR"] = self.flags
        env["KF_SKILLS_DIR"] = self.skills
        env["KF_HOME"] = os.path.join(self.tmp, "home")
        env.update(extra)
        return env

    def _cli(self, *args, **extra):
        """Corrida real del CLI: exit code, stdout y stderr reales."""
        return subprocess.run([sys.executable, os.path.join(TOOLS, "curator.py")] + list(args),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=REPO, env=self._env(**extra), timeout=120)

    @staticmethod
    def _lineas(r):
        return [l for l in ((r.stdout or "") + (r.stderr or "")).splitlines() if l.strip()]

    def _assert_fallo_en_primeras_lineas(self, r, ruta):
        """Todo fallo: exit != 0, la PRIMERA linea nombrada la ruta/vars, sin items."""
        self.assertNotReturnCodeZero(r)
        lineas = self._lineas(r)
        self.assertTrue(lineas and lineas[0].startswith(MENSAJE_ERROR),
                        "la primera linea debe ser el error de sumidero: %r" % lineas[:3])
        self.assertIn(ruta, lineas[0])
        self.assertIn("KF_KNOWLEDGE_", lineas[0])
        # sin items impublicables ni plan a medias
        self.assertNotIn('"items"', r.stdout)
        self.assertNotIn("OK  SKILL", r.stdout)
        self.assertNotIn("OK  PAGINA", r.stdout)
        self.assertNotIn("DRY ", r.stdout)

    def assertNotReturnCodeZero(self, r):
        self.assertNotEqual(r.returncode, 0,
                            "debia salir NON-ZERO; stdout=%r" % (r.stdout or "")[:400])
        self.assertEqual(r.returncode, cur.EXIT_SUMIDERO_INVALIDO, r.stdout or r.stderr)


# ============================================================ (a) store invalido
class CLIStoreInvalido(Base):
    def test_store_inexistente_sale_no_cero_y_nombra_la_ruta_en_la_primera_linea(self):
        """Regresion directa del bug: el run salia 0 con 'ERROR no existe ...'."""
        malo = os.path.join(self.tmp, "no-existe-ni-van-a-crearlo")
        r = self._cli("--plan", KF_KNOWLEDGE_STORE=malo)
        self._assert_fallo_en_primeras_lineas(r, malo)
        self.assertIn("KF_KNOWLEDGE_STORE", r.stdout)   # la variable que hay que arreglar
        self.assertIn("0 items emitidos", r.stdout)
        # la validacion solo inspecciona: no crea el destino ni escribe banderas
        self.assertFalse(os.path.exists(malo),
                         "la fase plan no debe crear el sumidero")
        self.assertEqual(os.listdir(self.flags), [],
                         "la fase plan no debe escribir banderas")

    def test_store_externo_sin_pages_nomina_la_ruta_de_pages(self):
        raiz = os.path.join(self.tmp, "checkout-sin-pages")
        os.makedirs(raiz)
        r = self._cli("--plan", KF_KNOWLEDGE_STORE=raiz)
        self._assert_fallo_en_primeras_lineas(r, os.path.join(raiz, "pages"))

    def test_backend_desconocido_sale_no_cero_nombrando_las_variables(self):
        r = self._cli("--plan", KF_KNOWLEDGE_BACKEND="postgres")
        self._assert_fallo_en_primeras_lineas(r, "postgres")
        self.assertIn("KF_KNOWLEDGE_BACKEND", r.stdout)
        self.assertIn("KF_KNOWLEDGE_STORE", r.stdout)

    def test_wiki_con_raiz_inexistente_tambien_falla_ruidoso(self):
        wiki = os.path.join(self.tmp, "wiki-que-no-existe")
        r = self._cli("--plan", KF_KNOWLEDGE_BACKEND="wiki", KF_KNOWLEDGE_STORE=wiki)
        self._assert_fallo_en_primeras_lineas(r, wiki)

    def test_apply_tambien_corta_en_fase_plan_antes_de_imprimir_ok(self):
        """El fallo es de FASE PLAN: --apply no llega a emitir un solo 'OK '."""
        malo = os.path.join(self.tmp, "nadie-me-abre")
        r = self._cli("--apply", "--dry-run", KF_KNOWLEDGE_STORE=malo)
        self._assert_fallo_en_primeras_lineas(r, malo)
        self.assertNotIn("nada que curar", r.stdout)
        self.assertEqual(os.listdir(self.flags), [])


# ============================================================ (b) store valido
class CLIStoreValido(Base):
    def setUp(self):
        super().setUp()
        self.ext = os.path.join(self.tmp, "ext")
        os.makedirs(os.path.join(self.ext, "pages"))
        self.wiki = os.path.join(self.tmp, "wiki")
        os.makedirs(self.wiki)

    def test_plan_con_store_externo_valido_sigue_saliendo_cero(self):
        r = self._cli("--plan", KF_KNOWLEDGE_STORE=self.ext)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[:800])
        plan = json.loads(r.stdout)             # la salida sigue siendo JSON puro
        for clave in ("generado", "banderas_abiertas", "banderas_unicas", "items",
                      "criterio_cierre"):
            self.assertIn(clave, plan)
        self.assertNotIn(MENSAJE_ERROR, r.stdout)
        self.assertEqual(os.listdir(self.flags), [])

    def test_plan_con_backend_wiki_valido_sigue_saliendo_cero(self):
        r = self._cli("--plan", KF_KNOWLEDGE_BACKEND="wiki", KF_KNOWLEDGE_STORE=self.wiki)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[:800])
        self.assertIn("items", json.loads(r.stdout))
        self.assertEqual(os.listdir(self.wiki), [],
                         "la validacion no debe crear la estructura de la wiki")

    def test_apply_con_store_valido_and_sin_banderas_como_antes(self):
        r = self._cli("--apply", "--dry-run", KF_KNOWLEDGE_STORE=self.ext)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[:800])
        self.assertIn("nada que curar: 0 banderas abiertas", r.stdout)
        self.assertNotIn(MENSAJE_ERROR, r.stdout)
        self.assertEqual(os.listdir(os.path.join(self.ext, "pages")), [])


# ============================================================ unidad en proceso
class ValidarSumideroEnProceso(Base):
    def _fijar(self, valor_kit):
        """Fija globals del curador y los restaura al terminar (env import-time intacta)."""
        for attr, valor in valor_kit:
            self.addCleanup(setattr, cur, attr, getattr(cur, attr))
            setattr(cur, attr, valor)

    def _kit_externo(self, ruta):
        return (("KF_DOMAIN_SINK", kf_store.EXTERNAL_BACKEND),
                ("KF_KNOWLEDGE_BACKEND", kf_store.EXTERNAL_BACKEND),
                ("KF_KNOWLEDGE_STORE", ruta))

    def test_sumidero_invalido_lanza_valueerror_con_ruta_y_variables(self):
        malo = os.path.join(self.tmp, "tampoco-existe")
        self._fijar(self._kit_externo(malo))
        with self.assertRaises(ValueError) as ctx:
            cur.validar_sumidero()
        mensaje = str(ctx.exception)
        self.assertIn(malo, mensaje)
        self.assertIn("KF_KNOWLEDGE_STORE", mensaje)
        self.assertFalse(os.path.exists(malo), "la validacion no crea el destino")
        self.assertEqual(os.listdir(self.flags), [])

    def test_sumidero_valido_devuelve_la_tienda_listad_sin_escribir(self):
        ext = os.path.join(self.tmp, "ext-ok")
        os.makedirs(os.path.join(ext, "pages"))
        self._fijar(self._kit_externo(ext))
        tienda = cur.validar_sumidero()
        self.assertEqual(tienda.name, kf_store.EXTERNAL_BACKEND)
        self.assertEqual(os.path.normcase(tienda.root),
                         os.path.normcase(os.path.abspath(ext)))
        self.assertEqual(os.listdir(self.flags), [])

    def test_adapter_validar_destino_nombrando_ruta_y_variable(self):
        malo = os.path.join(self.tmp, "raiz-ausente")
        with self.assertRaises(ValueError) as ctx:
            kf_store.validar_destino(kf_store.EXTERNAL_BACKEND, malo)
        self.assertIn(malo, str(ctx.exception))
        self.assertIn("KF_KNOWLEDGE_STORE", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx2:
            kf_store.validar_destino("postgres", malo)
        self.assertIn("KF_KNOWLEDGE_BACKEND", str(ctx2.exception))
        ext = os.path.join(self.tmp, "ext-ok2")
        os.makedirs(os.path.join(ext, "pages"))
        nombre, raiz = kf_store.validar_destino(kf_store.EXTERNAL_BACKEND, ext)
        self.assertEqual(nombre, kf_store.EXTERNAL_BACKEND)
        self.assertEqual(os.path.normcase(raiz), os.path.normcase(os.path.abspath(ext)))

    def test_main_en_proceso_devuelve_no_cero_con_el_error_en_la_primera_linea(self):
        malo = os.path.join(self.tmp, "store-de-thread-aislado")
        self._fijar(self._kit_externo(malo))
        argv_viejo = sys.argv
        salida = io.StringIO()
        try:
            sys.argv = ["curator.py", "--plan"]
            with contextlib.redirect_stdout(salida):
                codigo = cur.main()
        finally:
            sys.argv = argv_viejo
        self.assertEqual(codigo, cur.EXIT_SUMIDERO_INVALIDO)
        self.assertNotEqual(codigo, 0)
        primera = salida.getvalue().splitlines()[0]
        self.assertTrue(primera.startswith(MENSAJE_ERROR), primera)
        self.assertIn(malo, primera)


# ============================================================ contrato del repo
class ContratoDelRepo(Base):
    def test_el_default_del_repo_no_se_reemplazo(self):
        """Decision del dueno: el backend varia por instalacion, el default NO cambia."""
        with open(os.path.join(TOOLS, "kf_store.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('EXTERNAL_BACKEND = "gbrain"', src)
        self.assertEqual(kf_store.EXTERNAL_BACKEND, "gbrain")

    def test_el_env_del_hijo_nunca_apunta_al_store_real(self):
        """Aislamiento: ninguna KF_* recibida por el hijo puede salir del tempdir."""
        env = self._env()
        for var in VARS_DE_STORE:
            self.assertNotIn(var, env, "%s no debe heredarse al hijo" % var)
        for var in ("KF_STORE_DIR", "KF_SKILLS_DIR", "KF_HOME"):
            dentro = os.path.normcase(os.path.abspath(env[var]))
            self.assertTrue(dentro.startswith(os.path.normcase(os.path.abspath(self.tmp))),
                            "%s sale del tempdir del test: %s" % (var, env[var]))
        self.assertNotIn("gbrain-iarvis", " ".join(sorted(env.values())),
                         "el store real jamas entra al env de la corrida")


if __name__ == "__main__":
    unittest.main(verbosity=2)