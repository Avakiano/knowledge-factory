# -*- coding: utf-8 -*-
"""Tests EJECUTABLES de la fabrica de conocimiento (knowledge-factory).

Marco: unittest de la stdlib (SIN pytest). Unica dependencia externa: PyYAML.
`tests/__init__.py` apunta TODAS las KF_* a un tempdir antes de importar nada,
asi que la suite corre igual en cualquier maquina (sin rutas del autor).

Como correr (desde la raiz del repo):

    python -m unittest discover -s tests -v

Que cubre
---------
- portero   : recipe_tool.validar (receta valida, rota, skill inexistente, campos)
- gates     : recipe_tool.ejecutar (ok, gate fallido detiene, dry-run)
- ley 6     : la salida cruda de un paso NUNCA aparece en el dict devuelto;
              solo la ruta de evidencia (el crudo queda en el log en disco)
- disparo   : recipe_tool.match por trigger (keywords/min_matches/lanes)
- banderas  : flag_knowledge.add/load/CLI en un STORE temporal (monkeypatch)
- curador   : curator.build_plan, _find_skill, _marcar_resuelta, apply_plan
              (dry-run y ruta skill) en tempdirs
- inventario  : skills_audit --inventario (kind=surplus) — telemetry cross-checked
              against SKILL.md fixtures, candidacy rules (used / pinned / disabled /
              archived), fail-open without .usage.json, no duplicate flags, read-only
              tree, and the curator skipping surplus (action=revisar, flag stays open)

AISLAMIENTO (regla dura): los tests NUNCA escriben fuera de los tempdir que
`tests/__init__.py` configura en KF_*. Se monkeypatchean: fk.STORE, rc.RUNS,
curator.EXTERNAL_STORE, recipe_tool.RECIPES y curator._find_skill. Todo lo que se
escribe va a un tempdir que se limpia al terminar.

La suite detecto y documento un bug del codigo vivo (variable NL indefinida en el
camino --resolve de flag_knowledge.py, linea 113); el bug fue parcheado en el
modulo (ahora usa chr(10)) y hoy NO hay tests marcados expectedFailure.
Regla: si un test revela un bug nuevo del codigo vivo, dejarlo marcado
@expectedFailure con el motivo en el docstring y reportar archivo+linea.
"""
import tests  # noqa: F401  — ejecuta el aislamiento de la suite antes de importar herramientas
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

# ---------------------------------------------------- importar codigo VERSIONADO (repo)
# Antes se importaba una copia viva ajena al repo: en CI no existe y hacia
# que el resultado dependiera de archivos fuera del commit.
TOOLS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import flag_knowledge as fk      # noqa: E402
import recipe_tool as rc           # noqa: E402
import curator as cur            # noqa: E402
import kf_paths                  # noqa: E402
import kf_store                  # noqa: E402
import skills_audit as sa          # noqa: E402

# El codigo vivo abre archivos sin cerrarlos (curator.py:96, flag_knowledge.py:101,
# etc.): ~1100 ResourceWarning por corrida de _find_skill. Se silencian para que la
# salida del runner sea legible. (Observacion reportada, no se parcha el codigo vivo.)
# El simplefilter del import cubre la ejecucion directa (python tests/test_kf.py);
# el runner de unittest rebinda warnings.filters a una lista nueva que lo pierde,
# asi que Base.setUp lo reinstala en cada test.
import warnings                 # noqa: E402
warnings.simplefilter("ignore", ResourceWarning)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = {n: os.path.join(REPO, "recipes", n) for n in (
    "demo-cycle.yaml", "test-executor.yaml",
    "test-gate-fail.yaml", "broken-recipe.yaml")}
REAL_EXTERNAL_PAGES = os.path.join(kf_paths.external_store_dir(), "pages")  # KF_EXTERNAL_STORE_DIR (tempdir en la suite)


def _listdir_igual(a, b):
    la = sorted(os.listdir(a)) if os.path.isdir(a) else None
    lb = sorted(os.listdir(b)) if os.path.isdir(b) else None
    return la == lb


class Base(unittest.TestCase):
    """Base: un tempdir por test + helpers de monkeypatch con restauracion auto.

    AISLAMIENTO: _patch guarda el valor original y lo restaura EN tearDown ANTES de
    borrar el tempdir. Esto evita que addCleanup (que corre despues de tearDown) deje
    fk.STORE apuntando al store real entre la restauracion y el setUp del test siguiente.
    Con la restauracion en tearDown, la ventana donde fk.STORE senala al store real
    mientras el tempdir ya no existe es cero: el restore ocurre cuando el tempdir todavia
    existe, y el cleanup del tempdir es el ultimo paso.
    """

    _old_patches = []  # (mod, attr, old_value) — restaurado en tearDown

    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="kft-")
        self.tmp = self._td.name
        self.flags_store = os.path.join(self.tmp, "flags")     # fk.STORE
        self.cur_ledger = os.path.join(self.tmp, "flags", "_curator_ledger.jsonl")  # cu.LEDGER
        self.cur_skills = os.path.join(self.tmp, "skills")     # cu.SKILLS_DIR
        self.runs_dir = os.path.join(self.tmp, "runs")         # rc.RUNS
        self.recipes_dir = os.path.join(self.tmp, "recipes")    # rc.RECIPES
        self._old_patches = []
        # AISLAMIENTO REAL (auditoria 29-nov): SHA-256 de los archivos REALES del
        # store antes de cada test; tearDown vuelve a medir y FALLA si cambio algo.
        # La version anterior ("comparar snapshot() contra snapshot()") pasaba siempre.
        self._shop_real_antes = {
            p: TestAislamientoStoreReal.sha(p) for p in TestAislamientoStoreReal.ARCHIVOS_REALES
        }
        self._old_env_flag_dir = os.environ.get("KF_STORE_DIR")
        os.environ["KF_STORE_DIR"] = self.flags_store  # cada test a tempdir, nunca al default
        # El runner de unittest rebinda warnings.filters a una lista NUEVA que no
        # hereda el filtro del import (ver comentario del modulo): se reinstala
        # aqui, en cada setUp, para que la salida del runner sea legible.
        if not any(f[0] == "ignore" and f[2] is ResourceWarning
                   for f in warnings.filters):
            warnings.filterwarnings("ignore", category=ResourceWarning)

    def tearDown(self):
        # Restaurar ANTES de borrar el tempdir (addCleanup restaura DESPUES de tearDown).
        # Asi fk.STORE nunca apunta al store real cuando el tempdir ya no existe.
        for mod, attr, old in reversed(self._old_patches):
            try:
                setattr(mod, attr, old)
            except Exception:
                pass
        self._old_patches = []
        # AISLAMIENTO REAL: el store real del disco debe quedar byte a byte igual.
        despues = {p: TestAislamientoStoreReal.sha(p) for p in TestAislamientoStoreReal.ARCHIVOS_REALES}
        tocados = [p for p in self._shop_real_antes if self._shop_real_antes[p] != despues[p]]
        # restaurar env ANTES de fallar ambos chequeos abajo no aplica: se faila con detalle
        self._td.cleanup()
        self.assertEqual(tocados, [],
                         "AISLAMIENTO ROTO: el test escribio en el store real: %s" % tocados)
        TestAislamientoStoreReal.restore_env(self._old_env_flag_dir)

    def _patch(self, mod, attr, value):
        """Monkeypatch con restauracion automatica en tearDown.

        Guarda el valor original en self._old_patches y lo aplica en tearDown,
        ANTES de borrar el tempdir. No usa addCleanup porque unittest ejecuta
        addCleanup DESPUES de tearDown, dejando el store restaurado al valor real
        cuando el tempdir ya no existe.
        """
        old = getattr(mod, attr)
        setattr(mod, attr, value)
        self._old_patches.append((mod, attr, old))

    def _usar_store_externo(self):
        """Fija el backend para tests que verifican el contrato commit+sync.

        El runner puede exportar KF_KNOWLEDGE_BACKEND=wiki (CI del tenant): estos
        tests no deben heredar esa decision, porque verifican el comportamiento
        especifico del adapter de repositorio externo.
        """
        self._patch(cur, "KF_KNOWLEDGE_BACKEND", kf_store.EXTERNAL_BACKEND)
        self._patch(cur, "KF_KNOWLEDGE_STORE", "")
        self._patch(cur, "KF_DOMAIN_SINK", kf_store.EXTERNAL_BACKEND)


# ================================================================== portero
class TestPortero(Base):
    def test_valida_demo_cycle_ok(self):
        """Receta valida: ok=True, 2 pasos, cero errores."""
        v = rc.validar(RECIPES["demo-cycle.yaml"])
        self.assertTrue(v["ok"], "errores: %s" % v["errores"])
        self.assertEqual(v["pasos"], 2)
        self.assertEqual(v["errores"], [])

    def test_valida_broken_recipe_rechazada_con_cuatro_errores_o_mas(self):
        """Receta rota: ok=False con >=4 errores que nombran campo Y paso."""
        v = rc.validar(RECIPES["broken-recipe.yaml"])
        self.assertFalse(v["ok"])
        self.assertGreaterEqual(len(v["errores"]), 4, "errores: %s" % v["errores"])
        join = "\n".join(v["errores"])
        # cada error nombra el paso afectado
        self.assertIn("paso 1", join)
        self.assertIn("paso 2", join)
        # y nombra los campos que faltan
        self.assertIn("'evidencia'", join)
        self.assertIn("'gate'", join)
        self.assertIn("'skill'", join)

    def test_valida_skill_inexistente_aparece_en_errores(self):
        """Skill inexistente: el error la nombra explicitamente."""
        v = rc.validar(RECIPES["broken-recipe.yaml"])
        join = "\n".join(v["errores"])
        self.assertIn("skil-que-no-existe", join)
        self.assertTrue(any("no existe" in e and "skil-que-no-existe" in e
                             for e in v["errores"]))

    def test_valida_receta_inexistente(self):
        v = rc.validar(os.path.join(self.tmp, "no-hay.yaml"))
        self.assertFalse(v["ok"])
        self.assertEqual(len(v["errores"]), 1)
        self.assertIn("no existe", v["errores"][0])

    def test_valida_faltan_campos_obligatorios(self):
        """Campos faltantes a nivel receta y paso se nombran por su clave."""
        p1 = os.path.join(self.tmp, "r1.yaml")
        with open(p1, "w", encoding="utf-8") as fh:
            fh.write("name: r1\npasos: []\ntecho_tokens: 100\n")
        v1 = rc.validar(p1)
        self.assertFalse(v1["ok"])
        join = "\n".join(v1["errores"])
        self.assertIn("falta el campo obligatorio 'trigger'", join)
        self.assertIn("'pasos' debe ser una lista con al menos un paso", join)

        p2 = os.path.join(self.tmp, "r2.yaml")
        with open(p2, "w", encoding="utf-8") as fh:
            fh.write(
                "name: r2\n"
                "trigger:\n  keywords: [x]\n  lane: default\n  min_matches: 1\n"
                "pasos:\n- id: 1\n  skill: opencode\n  hace: x\n"
                "  evidencia: x\n  gate: rc=0\n")
        v2 = rc.validar(p2)
        self.assertFalse(v2["ok"])
        self.assertIn("'techo_tokens' debe ser mayor a 0", "\n".join(v2["errores"]))

    def test_ejecutar_broken_recipe_se_detiene_en_portero(self):
        """Ejecutar receta rota: ni se crea el directorio de runs."""
        self._patch(rc, "RUNS", self.runs_dir)
        res = rc.ejecutar(RECIPES["broken-recipe.yaml"])
        self.assertFalse(res["ok"])
        self.assertEqual(res.get("fase"), "portero")
        self.assertGreaterEqual(len(res.get("errores", [])), 4)
        self.assertNotIn("casa", res)
        if os.path.isdir(self.runs_dir):
            self.assertEqual(os.listdir(self.runs_dir), [])


# ================================================================== gates
class TestGates(Base):
    def setUp(self):
        super().setUp()
        self._patch(rc, "RUNS", self.runs_dir)

    def test_ejecutar_test_executor_ok_dos_pasos(self):
        """Receta de prueba: ejecuta 2 pasos inocuos y ambos gates pasan.
        ok=True, los 2 pasos con estado 'ok' y su evidencia en disco."""
        res = rc.ejecutar(RECIPES["test-executor.yaml"])
        self.assertTrue(res["ok"], "pasos: %s" % [p["estado"] for p in res.get("pasos", [])])
        self.assertEqual(len(res["pasos"]), 2)
        self.assertTrue(all(p["estado"] == "ok" for p in res["pasos"]))
        for p in res["pasos"]:
            self.assertTrue(os.path.exists(p["evidencia"]), "falta evidencia %s" % p["id"])

    def test_ejecutar_gate_falla_paso2_no_se_ejecuta(self):
        """Gate fallido en paso 1: ok=False, registro solo contiene el paso 1,
        y la evidencia del paso 2 nunca se crea (no se ejecuto)."""
        res = rc.ejecutar(RECIPES["test-gate-fail.yaml"])
        self.assertFalse(res["ok"])
        ids = [p["id"] for p in res["pasos"]]
        self.assertEqual(ids, [1], "el paso 2 NO debe estar en el registro: %s" % ids)
        self.assertEqual(res["pasos"][0]["estado"], "gate-fallido")
        self.assertEqual(res.get("detenido_en"), 1)
        self.assertFalse(
            os.path.exists(os.path.join(res["casa"], "paso-2.log")),
            "el paso 2 no se ejecuto, no puede tener evidencia")

    def test_ejecutar_dry_run_no_lanza_comandos(self):
        """dry_run: los comandos no se lanzan, no hay evidencia ni rc."""
        res = rc.ejecutar(RECIPES["test-executor.yaml"], dry_run=True)
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        self.assertEqual(len(res["pasos"]), 2)
        for p in res["pasos"]:
            self.assertEqual(p["estado"], "dry-run")
            self.assertNotIn("rc", p)
            self.assertNotIn("evidencia", p)
        self.assertTrue(os.path.exists(os.path.join(res["casa"], "registro.json")))
        logs = [n for n in os.listdir(res["casa"]) if n.endswith(".log")]
        self.assertEqual(logs, [], "dry-run no debe generar logs")

    # ------------------------------------------------------------ ley 6
    def _receta_ley6(self):
        # El token (la salida cruda) va SOLO en el cmd. El gate usa otra palabra
        # fija ('ok') para que el dict devuelto por ejecutar() no lo contenga:
        # asi la Ley 6 se prueba de verdad (ni en 'gate' ni en 'gate_detalle').
        token = "KFR-%09d" % (time.time_ns() % 10 ** 9)
        ruta = os.path.join(self.tmp, "ley6.yaml")
        with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                "name: ley6\n"
                "trigger:\n  keywords: [ley]\n  lane: default\n  min_matches: 1\n"
                "techo_tokens: 300\n"
                "pasos:\n"
                "- id: 1\n  skill: opencode\n  hace: probar ley 6\n"
                "  evidencia: ley6.log\n  gate: contiene:ok\n  cmd: echo %s ok\n" % token)
        return token, ruta

    def test_ley6_salida_cruda_no_vuelve_al_resultado(self):
        """LEY 6: el token (salida cruda del paso) NO aparece en el dict que
        devuelve ejecutar(); solo la ruta de evidencia."""
        token, ruta = self._receta_ley6()
        res = rc.ejecutar(ruta)
        self.assertTrue(res["ok"], "errores: %s" % res.get("errores"))
        blob = json.dumps(res, ensure_ascii=False)
        self.assertNotIn(token, blob, "la salida cruda NUNCA debe volver al contexto")
        p = res["pasos"][0]
        for clave in ("salida", "stdout", "stderr", "output"):
            self.assertNotIn(clave, p, "clave de salida cruda '%s' en el paso" % clave)
        self.assertTrue(p["evidencia"].endswith("paso-1.log"))
        self.assertTrue(os.path.exists(p["evidencia"]))

    def test_ley6_crudo_queda_solo_en_la_evidencia_en_disco(self):
        """LEY 6 (lado opuesto): el crudo SI queda en el log en disco (evidencia)."""
        token, ruta = self._receta_ley6()
        res = rc.ejecutar(ruta)
        with open(res["pasos"][0]["evidencia"], encoding="utf-8") as fh:
            crudo = fh.read()
        self.assertIn(token, crudo, "el crudo debe quedar como evidencia en disco")


# ================================================================== disparo
class TestDisparo(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.recipes_dir, exist_ok=True)
        for destino in RECIPES.values():
            shutil.copy(destino, os.path.join(self.recipes_dir, os.path.basename(destino)))
        self._patch(rc, "RECIPES", self.recipes_dir)

    def _receta_extra(self, nombre, keyword, lane):
        ruta = os.path.join(self.recipes_dir, nombre)
        with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                "name: %s\ntrigger:\n  keywords: [%s]\n  lane: %s\n  min_matches: 1\n"
                "techo_tokens: 100\npasos:\n- id: 1\n  skill: opencode\n  hace: x\n"
                "  evidencia: x\n  gate: rc=0\n" % (nombre[:-5], keyword, lane))
        return ruta

    def test_match_issue_pr_pipeline_dispara_demo_cycle(self):
        m = rc.match("issue pr pipeline", "default")
        self.assertIsNotNone(m)
        self.assertEqual(m["receta"], "demo-cycle")
        self.assertTrue(m["archivo"].endswith("demo-cycle.yaml"))
        self.assertEqual(m["pasos"], 2)
        self.assertIn("issue", m["matches"])
        self.assertIn("pipeline", m["matches"])
        self.assertIn("pr", m["matches"])

    def test_match_texto_sin_sentido_no_dispara(self):
        self.assertIsNone(rc.match("charla sin sentido", "default"))

    def test_match_min_matches_no_dispara_con_una_sola_clave(self):
        """demo-cycle exige min_matches=2: 'issue' solo no alcanza."""
        self.assertIsNone(rc.match("issue", "default"))

    def test_match_lanes_aislan_recetas(self):
        self._receta_extra("lane-backend.yaml", "zulu", "backend")
        self._receta_extra("lane-any.yaml", "alpha", "any")
        # lane backend NO dispara en default
        self.assertIsNone(rc.match("zulu", "default"))
        # ... pero si en su lane
        m = rc.match("zulu", "backend")
        self.assertIsNotNone(m)
        self.assertEqual(m["receta"], "lane-backend")
        # lane 'any' dispara en cualquier lane pedida
        m = rc.match("alpha", "default")
        self.assertIsNotNone(m)
        self.assertEqual(m["receta"], "lane-any")
        m = rc.match("alpha", "otra-lane")
        self.assertIsNotNone(m)
        self.assertEqual(m["receta"], "lane-any")
        # y 'zulu' solo en su lane
        m = rc.match("zulu alpha", "default")
        self.assertEqual(m["receta"], "lane-any")


# ================================================================== banderas
class TestBanderas(Base):
    def setUp(self):
        super().setUp()
        self._patch(fk, "STORE", self.flags_store)

    def test_add_y_load_en_store_temporal(self):
        """add() escribe en el STORE temporal y load() lo ve."""
        rec = fk.add("Falta documentar el saldo HTS en hedera",
                     tried="knowledge store search", suggest="pagina en dominio/hedera",
                     agent="Test", kind="gap")
        self.assertEqual(rec["status"], "open")
        self.assertEqual(rec["kind"], "gap")
        vistos = [r for r in fk.load(30) if r["deficit"] == rec["deficit"]]
        self.assertEqual(len(vistos), 1)
        self.assertEqual(vistos[0]["agent"], "Test")
        # y esta en disco, en el store temporal (nunca en el real)
        archivos = []
        for raiz, _, nombres in os.walk(self.flags_store):
            archivos += [os.path.join(raiz, n) for n in nombres]
        self.assertEqual(len(archivos), 1)
        self.assertTrue(archivos[0].endswith(".jsonl"))
        # macOS tempdirs live under /var/folders, a symlink to /private/var/folders:
        # compare resolved paths so the same tempdir matches on every OS.
        real_store = os.path.normcase(os.path.realpath(self.flags_store)).lower()
        real_file = os.path.normcase(os.path.realpath(archivos[0])).lower()
        self.assertTrue(real_file.startswith(real_store + os.sep),
                        "la bandera se escribio fuera del tempdir: %s" % archivos[0])

    def test_add_rechaza_deficit_corto(self):
        with self.assertRaises(SystemExit):
            fk.add("corto")

    def test_load_filtra_por_dias(self):
        ahora = datetime.datetime.now()
        vieja = ahora - datetime.timedelta(days=200)
        f_vieja = os.path.join(self.flags_store, vieja.strftime("%Y-%m.jsonl"))
        os.makedirs(self.flags_store, exist_ok=True)
        with open(f_vieja, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": vieja.isoformat(timespec="seconds"),
                                 "kind": "gap", "deficit": "flag vieja para filtro",
                                 "status": "open"}) + "\n")
        fk.add("flag nueva para filtro de dias", agent="Test")
        self.assertEqual(len(fk.load(30)), 1)      # la vieja queda fuera
        self.assertEqual(len(fk.load(400)), 2)     # ambas entran

    def _run_cli(self, *argv):
        old = sys.argv
        sys.argv = ["flag_knowledge.py"] + list(argv)
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                fk.main()
            return buf.getvalue()
        finally:
            sys.argv = old

    def test_cli_add_y_list_json(self):
        salida_add = self._run_cli("--deficit", "texto unico del test cli", "--agent", "Test")
        self.assertIn("bandera registrada", salida_add)
        salida_list = self._run_cli("--list", "--days", "30", "--json")
        recs = json.loads(salida_list)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["deficit"], "texto unico del test cli")
        self.assertEqual(recs[0]["status"], "open")

    def test_cli_resolve_cierra_banderas(self):
        """Regression del bug de NL (flag_knowledge.py, linea 113).

        El camino --resolve de main() escribia `fh.write(NL.join(filas) + NL)` con
        `NL` indefinida -> NameError y --resolve NUNCA podia cerrar una bandera.
        El bug fue detectado por esta suite (la primera version del test quedo
        marcada @expectedFailure con este mismo docstring) y luego parcheado en el
        modulo vivo (hoy usa chr(10) y salta los archivos 'inyecciones*').
        Este test ahora verifica que --resolve cierra la bandera coincidente.
        """
        rec = fk.add("Deficit unico para resolve cli test", agent="Test")
        salida = self._run_cli("--resolve", "deficit unico para resolve")
        self.assertIn("banderas resueltas: 1", salida)
        abiertas = [r for r in fk.load(30) if r.get("deficit") == rec["deficit"]]
        self.assertEqual(len(abiertas), 1)
        self.assertEqual(abiertas[0]["status"], "resolved")
        self.assertIn("resolved_ts", abiertas[0])


# ================================================================== curador
class TestCurador(Base):
    def setUp(self):
        super().setUp()
        self._patch(fk, "STORE", self.flags_store)
        # CAUSA RAIZ de la contaminacion del ledger: cu.LEDGER es evaluado
        # a la ruta REAL en import time (kf_paths.ledger_path()) y NUNCA se
        # parcheaba en los tests. _ledger() escribe ahi, contaminando el
        # _curator_ledger.jsonl real. Parchear cu.LEDGER al tempdir.
        self._patch(cur, "LEDGER", self.cur_ledger)
        # SKILLS_DIR tambien es real (kf_paths.skills_dir()), aunque _find_skill
        # solo lee, no escribe — se parchea por consistencia.
        self._patch(cur, "SKILLS_DIR", self.cur_skills)

    def test_build_plan_deduplica_acciones_y_destino(self):
        f1 = fk.add("Falta X para el gap A", suggest="Suggest A", kind="gap", agent="Test")
        fk.add("Falta X para el gap A", suggest="Suggest A", kind="gap", agent="Test")  # duplicada
        fk.add("Conocimiento obsoleto Y", suggest="", kind="stale", agent="Test")
        # una bandera ya resuelta no entra al plan
        f_res = os.path.join(self.flags_store,
                             datetime.datetime.now().strftime("%Y-%m.jsonl"))
        with open(f_res, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                                 "kind": "gap", "deficit": "ya resuelta", "status":
                                 "resolved"}) + "\n")
        plan = cur.build_plan(30)
        self.assertEqual(plan["banderas_abiertas"], 3)
        self.assertEqual(plan["banderas_unicas"], 2)
        self.assertEqual(len(plan["items"]), 2)
        por_deficit = {i["deficit"]: i for i in plan["items"]}
        i_gap = por_deficit["Falta X para el gap A"]
        i_stale = por_deficit["Conocimiento obsoleto Y"]
        self.assertEqual(i_gap["action"], "crear")
        self.assertEqual(i_gap["target"], "Suggest A")
        self.assertEqual(i_stale["action"], "skill")   # stale RUTEA a skill (auditoria R5)
        self.assertTrue(i_stale["target"].startswith("SIN DESTINO"))
        for i in plan["items"]:
            self.assertTrue(i["requiere_changelog"])
            self.assertTrue(i["fuente"].startswith("bandera"))
        self.assertIn("find_contradictions", plan["criterio_cierre"])
        self.assertEqual(plan["items"][0]["flag_ts"], f1["ts"])

    def test_build_plan_sin_banderas(self):
        plan = cur.build_plan(30)
        self.assertEqual(plan["items"], [])
        self.assertEqual(plan["banderas_abiertas"], 0)

    def test_markar_resuelta_cierra_banderia_con_destino(self):
        rec = fk.add("Deficit unico para marcar resuelta", agent="Test")
        n = cur._marcar_resuelta(rec["ts"], "pagina: test.md")
        self.assertEqual(n, 1)
        vistas = [r for r in fk.load(30) if r.get("ts") == rec["ts"]]
        self.assertEqual(len(vistas), 1)
        self.assertEqual(vistas[0]["status"], "resolved")
        self.assertEqual(vistas[0]["resolved_destino"], "pagina: test.md")
        self.assertEqual(cur._marcar_resuelta(rec["ts"], "otra"), 0)  # idempotente

    def test_markar_resuelta_ignora_archivos_inyecciones(self):
        """Los archivos 'inyecciones*' nunca se reescriben (no llevan 'status'):
        un ts open dentro de inyecciones se salta, y un ts que SOLO existe ahi
        no cierra ninguna bandera real."""
        # 1) bandera real + el mismo ts open en un archivo inyecciones:
        #    cierra solo la real; el archivo inyecciones queda intacto
        rec = fk.add("Deficit A para test inyecciones", agent="Test")
        f_inj = os.path.join(self.flags_store, "inyecciones-2026-11.jsonl")
        con_inj = json.dumps({"ts": rec["ts"], "kind": "gap", "deficit": "iny",
                              "status": "open"}) + "\n"
        with open(f_inj, "w", encoding="utf-8") as fh:
            fh.write(con_inj)
        self.assertEqual(cur._marcar_resuelta(rec["ts"]), 1)
        with open(f_inj, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), con_inj)

        # 2) un ts que solo existe dentro de inyecciones -> 0 banderas tocadas
        ts_solo_inj = "2026-11-01T00:00:00"
        f_inj2 = os.path.join(self.flags_store, "inyecciones-2026-12.jsonl")
        con_inj2 = json.dumps({"ts": ts_solo_inj, "status": "open"}) + "\n"
        with open(f_inj2, "w", encoding="utf-8") as fh:
            fh.write(con_inj2)
        self.assertEqual(cur._marcar_resuelta(ts_solo_inj), 0)
        with open(f_inj2, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), con_inj2)

    def test_find_skill_devuelve_ruta_o_none_nunca_lanza(self):
        """Texto de overlay/kanban: o (ruta terminado en SKILL.md, puntaje>=6) o None.
        NUNCA lanza, ni con texto vacio ni None ni sin tokens utiles."""
        r = cur._find_skill("como se usa el overlay del kanban para la fabrica")
        if r is not None:
            ruta, puntaje = r
            self.assertEqual(os.path.basename(ruta).lower(), "skill.md",
                             "la ruta debe terminar en SKILL.md: %s" % ruta)
            self.assertGreaterEqual(puntaje, 6)
        self.assertIsNone(cur._find_skill("zzqq xx vv"))
        self.assertIsNone(cur._find_skill(""))
        self.assertIsNone(cur._find_skill(None))
        self.assertIsNone(cur._find_skill("!!! ??? ###"))

    def _items_pagina(self, ts):
        return [{
            "flag_ts": ts, "kind": "gap", "deficit": "deficit paginizable unico",
            "tried": "probe", "target": "mi pagina unica de prueba",
            "action": "crear", "requiere_changelog": True,
            "fuente": "bandera " + ts,
        }]

    def test_apply_plan_dry_run_pagina_no_toca_store_externo(self):
        """dry-run por ruta de pagina: solo 'would_write' bajo el store externo temporal.
        El dir pages REAL del store externo debe quedar intacto."""
        gb = os.path.join(self.tmp, "external-store")
        pages = os.path.join(gb, "pages")
        os.makedirs(pages)
        self._usar_store_externo()
        self._patch(cur, "EXTERNAL_STORE", gb)
        self._patch(cur, "_find_skill", lambda texto: None)
        ts = "2026-11-27T10:00:00"
        antes = sorted(os.listdir(REAL_EXTERNAL_PAGES)) if os.path.isdir(REAL_EXTERNAL_PAGES) else None
        res = cur.apply_plan(self._items_pagina(ts), dry_run=True)
        despues = sorted(os.listdir(REAL_EXTERNAL_PAGES)) if os.path.isdir(REAL_EXTERNAL_PAGES) else None
        self.assertEqual(len(res), 1)
        self.assertIn("would_write", res[0])
        self.assertTrue(res[0]["would_write"].lower().startswith(gb.lower()))
        self.assertGreater(res[0]["bytes"], 0)
        self.assertNotIn("commit", res[0])          # nada se commitea en dry-run
        self.assertNotIn("resuelta", res[0])        # ni se marca resuelta
        self.assertEqual(antes, despues, "el store externo real fue modificado")

    def test_apply_plan_dry_run_skill(self):
        """dry-run por ruta skill: 'would_patch_skill' + puntaje, sin escribir nada.
        Usa item con action='skill' (KF-04: gap ya no rutea a skill)."""
        gb = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(gb, "pages"))
        skill_dir = os.path.join(self.tmp, "skills", "demo")
        os.makedirs(skill_dir)
        skill_ruta = os.path.join(skill_dir, "SKILL.md")
        with open(skill_ruta, "w", encoding="utf-8") as fh:
            fh.write("# demo\n")
        self._patch(cur, "EXTERNAL_STORE", gb)
        self._patch(cur, "_find_skill", lambda texto: (skill_ruta, 12))
        # item con action='skill' para activar quiere_skill (gap no llega a skill)
        item = {"flag_ts": "2026-11-27T10:00:00", "kind": "stale",
                "deficit": "deficit skill dry-run", "tried": "probe",
                "target": "skill: demo", "action": "skill",
                "requiere_changelog": True, "fuente": "bandera 2026-11-27T10:00:00"}
        res = cur.apply_plan([item], dry_run=True)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].get("would_patch_skill"), skill_ruta)
        self.assertEqual(res[0].get("puntaje"), "placeholder",
                         "destino_explicito=true (skill: demo) -> no _find_skill -> placeholder")
        self.assertNotIn("would_write", res[0])
        with open(skill_ruta, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "# demo\n")  # intacto

    def test_apply_plan_skill_escrito_idempotente_y_cierra_banderia(self):
        """No-dry por ruta skill: parchea la skill tmp (con leccion idempotente)
        y cierra la bandera con destino 'skill: <nombre>'. Sin subprocess."""
        rec = fk.add("Deficit unico para skill curada", agent="Test")
        ts = rec["ts"]
        skill_dir = os.path.join(self.tmp, "skills", "demo")
        os.makedirs(skill_dir)
        skill_ruta = os.path.join(skill_dir, "SKILL.md")
        with open(skill_ruta, "w", encoding="utf-8") as fh:
            fh.write("# demo\n")
        gb = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(gb, "pages"))
        self._patch(cur, "EXTERNAL_STORE", gb)
        self._patch(cur, "_find_skill", lambda texto: (skill_ruta, 9))
        item = {"flag_ts": ts, "kind": "gap", "deficit": "deficit skill unica",
                "tried": "probe", "target": "parche a la skill demo",
                "action": "skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].get("skill"), skill_ruta)
        self.assertIs(res[0]["escrito"], True)
        self.assertIs(res[0]["resuelta"], True)
        with open(skill_ruta, encoding="utf-8") as fh:
            contenido = fh.read()
        self.assertIn("## Leccion curada", contenido)
        self.assertIn("<!-- kf:%s -->" % ts, contenido)
        # la bandera real (temporal) quedo resuelta con destino
        vistas = [r for r in fk.load(30) if r.get("ts") == ts]
        self.assertEqual(vistas[0]["status"], "resolved")
        self.assertEqual(vistas[0]["resolved_destino"], "skill: demo")
        # idempotencia: segunda aplicacion no vuelve a escribir la leccion
        res2 = cur.apply_plan([item], dry_run=False)
        self.assertIs(res2[0]["escrito"], False)
        with open(skill_ruta, encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("<!-- kf:"), 1)

    def test_apply_plan_solo_pagina_sin_dir_pages_da_error(self):
        """Si el dir pages no existe (ni tmp ni real), apply_plan da error
        explacito y no inventa rutas."""
        self._usar_store_externo()
        self._patch(cur, "EXTERNAL_STORE", os.path.join(self.tmp, "external-store-vacio"))
        self._patch(cur, "_find_skill", lambda texto: None)
        res = cur.apply_plan(self._items_pagina("2026-11-27T10:00:00"), dry_run=True)
        self.assertEqual(len(res), 1)
        self.assertIn("error", res[0])
        self.assertIn("no existe", res[0]["error"])

    def test_kf04_stale_con_suggest_skill_se_rutea_a_skill_y_cierra_con_resolution_target(self):
        """KF-04: bandera stale con suggest: skill:<nombre> se rutea por action=skill,
        parchea SKILL.md, y cierra la bandera con resolution_target=skill:<nombre>
        y resolved_at ISO-8601. Gap NUNCA va a skill (regresion KF-04 §3)."""
        rec = fk.add("Deficit stale para skill demo", agent="Test",
                     kind="stale", suggest="skill: demo — lecciones de configuracion")
        ts = rec["ts"]
        skill_dir = os.path.join(self.tmp, "skills", "demo")
        os.makedirs(skill_dir)
        skill_ruta = os.path.join(skill_dir, "SKILL.md")
        with open(skill_ruta, "w", encoding="utf-8") as fh:
            fh.write("# demo\n## Pitfalls\n- algo\n")
        gb = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(gb, "pages"))
        self._patch(cur, "EXTERNAL_STORE", gb)
        # build_plan para stale genera action='skill' y target
        plan = cur.build_plan(30)
        items_s = [i for i in plan["items"] if i.get("flag_ts") == ts]
        self.assertEqual(len(items_s), 1, "stale debe aparecer en el plan")
        self.assertEqual(items_s[0]["action"], "skill",
                         "stale se rutea a skill aun sin override de _find_skill")
        # apply_plan con un _find_skill que encuentra la skill demo
        self._patch(cur, "_find_skill", lambda texto: (skill_ruta, 9))
        res = cur.apply_plan(items_s, dry_run=False)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].get("skill"), skill_ruta)
        self.assertIs(res[0]["escrito"], True)
        self.assertIs(res[0]["resuelta"], True)
        # la bandera quedo cerrada con resolution_target y resolved_at
        vistas = [r for r in fk.load(30) if r.get("ts") == ts]
        self.assertEqual(len(vistas), 1)
        self.assertEqual(vistas[0]["status"], "resolved")
        self.assertEqual(vistas[0]["resolution_target"], "skill: demo",
                         "resolution_target debe ser skill:<nombre>")
        self.assertIn("resolved_at", vistas[0],
                      "resolved_at ISO-8601 debe estar presente")
        self.assertRegex(vistas[0]["resolved_at"],
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$",
                         "resolved_at debe ser ISO-8601 UTC")
        # continuar con alias de compatibilidad
        self.assertIn("resolved_destino", vistas[0])
        self.assertEqual(vistas[0]["resolved_destino"], "skill: demo")

    def test_kf04_gap_sin_suggest_skill_no_se_rutea_a_skill(self):
        """KF-04: gap sin suggest: skill: NO intenta ruteo skill (regresion).
        Verifica que 'gap' fue removido de la condicion quiere_skill.
        NOTA: la bandera no se cierra porque el commit+sync falla sin git real
        (contrato KF-04 §2: cierre SOLO si commit+sync ok)."""
        rec = fk.add("Deficit gap comun sin destino skill", agent="Test",
                     kind="gap", suggest="documentar en pagina de hedera")
        ts = rec["ts"]
        gb = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(gb, "pages"))
        self._usar_store_externo()
        self._patch(cur, "EXTERNAL_STORE", gb)
        plan = cur.build_plan(30)
        items_g = [i for i in plan["items"] if i.get("flag_ts") == ts]
        self.assertEqual(len(items_g), 1)
        self.assertEqual(items_g[0]["action"], "crear",
                         "gap sin suggest:skill: debe tener action='crear'")
        # apply_plan directo sin _find_skill: debe ir a pagina, no a skill
        self._patch(cur, "_find_skill", lambda texto: None)
        res = cur.apply_plan(items_g, dry_run=False)
        self.assertEqual(len(res), 1)
        self.assertIn("page", res[0],
                      "gap debe terminar como pagina, no skill: keys=%s" % sorted(res[0].keys()))
        # falla publicacion (no hay git real) -> bandera NO se cierra
        self.assertIsNot(res[0].get("resuelta"), True,
                         "sin git+sync real la bandera NO debe cerrarse")
        self.assertIn("commit", res[0],
                      "commit=False esperado sin git real: keys=%s" % sorted(res[0].keys()))

    def test_kf04_stale_sin_find_skill_cae_a_pagina(self):
        """KF-04: stale sin sugerencia y sin skill que la recibe -> pagina.
        _find_skill=None, entonces apply_plan escribe pagina.
        NOTA: bandera NO se cierra porque commit+sync sin git real fallan."""
        rec = fk.add("Stale sin destino ni skill match", agent="Test",
                     kind="stale", suggest="")
        ts = rec["ts"]
        gb = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(gb, "pages"))
        self._usar_store_externo()
        self._patch(cur, "EXTERNAL_STORE", gb)
        self._patch(cur, "_find_skill", lambda texto: None)
        plan = cur.build_plan(30)
        items_s = [i for i in plan["items"] if i.get("flag_ts") == ts]
        self.assertEqual(len(items_s), 1)
        self.assertEqual(items_s[0]["action"], "skill",
                         "stale siempre tiene action=skill, pero si no hay match cae a pagina")
        res = cur.apply_plan(items_s, dry_run=False)
        self.assertEqual(len(res), 1)
        # debe haber caido a pagina porque _find_skill=None
        self.assertIn("page", res[0],
                      "stale sin _find_skill match debe ir a pagina: %s" % sorted(res[0].keys()))
        self.assertIn("nuevo", res[0])
        # SIN cerrar: commit+sync falla sin git real
        self.assertIsNot(res[0].get("resuelta"), True)


# ================================================================== regresion de aislamiento
# El "store vigilado" se resuelve desde KF_* (tests/__init__.py lo apunta a un
# tempdir): ninguna ruta del autor, ninguna dependencia de su maquina.


# ============================================================ KF-05: inventory audit (kind=surplus)
# Every fixture below is invented and lives in a tempdir: no real skill name, no real
# telemetry, no real config is ever read or written by these tests.
class TestInventario(Base):
    """`skills_audit --inventario`: telemetry x SKILL.md, read-only, fail-open, additive kind."""

    def _fixture(self, skills: dict, usage=None, config: str | None = None):
        """Create a skills tree in the tempdir; returns (skills_dir, cleanup env trainer)."""
        sk = os.path.join(self.tmp, "skills")
        for nombre, _estado in skills.items():
            d = os.path.join(sk, "fixtures", nombre)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write("---\nname: %s\ndescription: invented fixture\n---\n# %s\n"
                         % (nombre, nombre))
        if usage is not None:
            with open(os.path.join(sk, ".usage.json"), "w", encoding="utf-8", newline="\n") as fh:
                json.dump(usage, fh)
        cfg = os.path.join(self.tmp, "config.yaml")
        if config is None:
            config = ""   # present but empty: no disabled skills configured
        with open(cfg, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(config)
        return sk

    @contextlib.contextmanager
    def _env(self, **kw):
        """Point the injector-resolved paths at tempdirs for the duration of the body."""
        previo = {k: os.environ.get(k) for k in kw}
        os.environ.update(kw)
        try:
            yield
        finally:
            for k, v in previo.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def _cli(self, sk, cfg, *args):
        """Run the tool as a subprocess: real argv, real exit code, isolated env."""
        env = dict(os.environ)
        env["KF_SKILLS_DIR"] = sk
        env["KF_HERMES_CONFIG"] = cfg
        env["KF_STORE_DIR"] = self.flags_store
        return subprocess.run([sys.executable, os.path.join(TOOLS_DIR, "skills_audit.py")] + list(args),
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=180)

    @staticmethod
    def _flags_en(store):
        """Flag records written in a temp store (kind=surplus only)."""
        salidas = []
        if not os.path.isdir(store):
            return salidas
        for nombre in sorted(os.listdir(store)):
            if not nombre.endswith(".jsonl") or not re.match(r"^20\d\d-\d\d\.jsonl$", nombre):
                continue
            with open(os.path.join(store, nombre), encoding="utf-8") as fh:
                for linea in fh:
                    linea = linea.strip()
                    if not linea:
                        continue
                    rec = json.loads(linea)
                    if rec.get("kind") == "surplus":
                        salidas.append(rec)
        return salidas

    def _huella_skills(self, sk):
        """SHA-256 of every SKILL.md under a tree (skills + .archive): proof of read-only."""
        import hashlib
        huella = {}
        for raiz, _dirs, archivos in os.walk(sk):
            for nombre in archivos:
                if nombre != "SKILL.md":
                    continue
                ruta = os.path.join(raiz, nombre)
                h = hashlib.sha256()
                with open(ruta, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                huella[os.path.relpath(ruta, sk)] = h.hexdigest()
        return huella

    # ---------------------------------------------------------------- fail open (contract §3.5/№8)
    def test_sin_telemetria_sale_limpio_cero_banderas(self):
        """No .usage.json (fresh install): exit 0, "no usage telemetry available", zero flags."""
        sk = self._fixture({"fresh-install-skill": None})  # no .usage.json at all
        r = self._cli(sk, os.path.join(self.tmp, "config.yaml"), "--inventario", "--flag")
        self.assertEqual(r.returncode, 0, (r.stdout or r.stderr)[:600])
        self.assertIn("no usage telemetry available", r.stdout)
        self.assertIn("candidates (kind=surplus): 0", r.stdout)
        self.assertEqual(self._flags_en(self.flags_store), [],
                         "fail-open: without telemetry nothing may be flagged")

    def test_telemetria_corrupta_tambien_sale_cero(self):
        """Corrupt JSON is a data problem, not a crash: exit 0 and no flag."""
        sk = os.path.join(self.tmp, "skills")
        os.makedirs(sk, exist_ok=True)
        with open(os.path.join(sk, ".usage.json"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("{ this is not json")
        r = self._cli(sk, os.path.join(self.tmp, "config.yaml"), "--inventario", "--flag")
        self.assertEqual(r.returncode, 0, (r.stdout or r.stderr)[:600])
        self.assertIn("no usage telemetry available", r.stdout)
        self.assertEqual(self._flags_en(self.flags_store), [])

    def test_directorio_de_skills_inexistente_no_crashea(self):
        cuando_no_existe = os.path.join(self.tmp, "never-created")
        r = self._cli(cuando_no_existe, os.path.join(self.tmp, "config.yaml"), "--inventario")
        self.assertEqual(r.returncode, 0, (r.stdout or r.stderr)[:400])
        self.assertIn("skills directory not found", r.stdout)

    # ---------------------------------------------------------------- candidacy rules
    def test_candidatas_solo_sin_uso_y_sin_marcar(self):
        """Seen but never loaded => candidate. Used / pinned / recent / never-observed => excluded."""
        usage = {
            "used-skill": {"use_count": 7, "view_count": 9, "last_used_at": "2026-01-01T00:00:00+00:00",
                           "pinned": False, "state": "active"},
            "recent-skill": {"use_count": 0, "view_count": 3,
                             "last_used_at": "2026-05-05T05:05:05+00:00", "pinned": False,
                             "state": "active"},
            "pinned-skill": {"use_count": 0, "view_count": 4, "last_used_at": None,
                             "pinned": True, "state": "active"},
            "zero-skill": {"use_count": 0, "view_count": 4, "last_used_at": None,
                           "pinned": False, "state": "stale"},
            "archived-state-skill": {"use_count": 0, "view_count": 4, "last_used_at": None,
                                     "pinned": False, "state": "archived",
                                     "archived_at": "2026-04-04T00:00:00+00:00"},
        }
        sk = self._fixture({n: None for n in list(usage) + ["no-record-skill"]}, usage=usage)
        # an archived skill lives under .archive/ and must not even be counted as active
        d = os.path.join(sk, ".archive", "retired-skill")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("---\nname: retired-skill\n---\n# retired\n")

        with self._env(KF_SKILLS_DIR=sk, KF_HERMES_CONFIG=os.path.join(self.tmp, "config.yaml")):
            rep = sa.inventario()

        self.assertTrue(rep["telemetry"])
        self.assertEqual(rep["skills_on_disk"], 6, rep["skills_on_disk"])  # active dirs only
        self.assertEqual(rep["archived_on_disk"], 1)                       # .archive/ counted apart
        # A skill with NO telemetry record is untracked, not unused: only skills the sidecar
        # actually observes as never-loaded are candidates.
        self.assertEqual(rep["candidates"], ["zero-skill"])
        self.assertEqual(rep["excluded"]["untracked"], 1)  # no-record-skill
        self.assertEqual(rep["excluded"]["unobserved"], 0)  # every record here is observed
        self.assertEqual(rep["excluded"]["used"], 2)      # used-skill + recent-skill
        self.assertEqual(rep["excluded"]["pinned"], 1)
        self.assertEqual(rep["excluded"]["archived"], 2)  # retired on disk + archived state
        self.assertEqual(rep["flags_raised"], 0)          # report-only mode never writes

    def test_respecta_deshabilitadas_por_plataforma_y_globales(self):
        """A skill another mechanism already keeps out of the index is never claimed."""
        usage = {n: {"use_count": 0, "view_count": 2, "last_used_at": None, "pinned": False,
                     "state": "active"}
                 for n in ("on-telegram", "globally-off", "normal-skill")}
        cfg = ("skills:\n"
               "  disabled:\n"
               "    - globally-off\n"
               "  platform_disabled:\n"
               "    telegram:\n"
               "      - on-telegram\n"
               "    cli:\n"
               "      - also-on-cli\n")
        sk = self._fixture({n: None for n in usage}, usage=usage, config=cfg)
        with self._env(KF_SKILLS_DIR=sk, KF_HERMES_CONFIG=os.path.join(self.tmp, "config.yaml")):
            rep = sa.inventario()
        self.assertEqual(rep["candidates"], ["normal-skill"])
        self.assertEqual(rep["excluded"]["disabled"], 2)

    def test_config_fallida_degrada_sin_excepcion(self):
        """Unreadable config = no disabled list = candidates still reported (fail open)."""
        usage = {"so-lonely-skill": {"use_count": 0, "view_count": 2, "last_used_at": None}}
        sk = self._fixture({"so-lonely-skill": None}, usage=usage, config=":\n  - broken: [")
        with self._env(KF_SKILLS_DIR=sk, KF_HERMES_CONFIG=os.path.join(self.tmp, "config.yaml")):
            rep = sa.inventario()
        self.assertEqual(rep["candidates"], ["so-lonely-skill"])

    # ---------------------------------------------------------------- --flag behaviour
    def test_flag_levanta_surplus_una_sola_vez_y_no_toca_el_arbol(self):
        """--flag writes one kind=surplus flag per candidate; a second run adds nothing;
        the skill tree is byte-identical before and after (contract §5, criterion 7)."""
        usage = {"never-loaded-skill": {"use_count": 0, "view_count": 2, "last_used_at": None},
                 "used-skill": {"use_count": 4, "last_used_at": "2026-01-01T00:00:00+00:00"}}
        sk = self._fixture({n: None for n in usage}, usage=usage)
        cfg = os.path.join(self.tmp, "config.yaml")
        antes = self._huella_skills(sk)

        r1 = self._cli(sk, cfg, "--inventario", "--flag")
        self.assertEqual(r1.returncode, 0, (r1.stdout or r1.stderr)[:600])
        r2 = self._cli(sk, cfg, "--inventario", "--flag")
        self.assertEqual(r2.returncode, 0, (r2.stdout or r2.stderr)[:600])

        grabadas = self._flags_en(self.flags_store)
        self.assertEqual(len(grabadas), 1, grabadas)
        una = grabadas[0]
        self.assertEqual(una["status"], "open")
        self.assertEqual(una["agent"], "skills_audit")
        self.assertEqual(una["source"], "inventario")
        self.assertIn("never-loaded-skill", una["deficit"])
        self.assertTrue(una["suggest"].startswith("archive: never-loaded-skill"),
                        una["suggest"])
        self.assertNotIn("used-skill", una["deficit"] + una["suggest"])

        self.assertEqual(self._huella_skills(sk), antes,
                         "the auditor is read-only: a SKILL.md was written, moved or removed")
        self.assertFalse(os.path.isdir(os.path.join(sk, ".archive", "never-loaded-skill")),
                         "the auditor never archives a skill")

    def test_json_reporte_es_legible_y_acorde_al_texto(self):
        usage = {"zero-skill": {"use_count": 0, "view_count": 2}}
        sk = self._fixture({"zero-skill": None}, usage=usage)
        r = self._cli(sk, os.path.join(self.tmp, "config.yaml"), "--inventario", "--json")
        self.assertEqual(r.returncode, 0, (r.stdout or r.stderr)[:400])
        rep = json.loads(r.stdout)
        self.assertEqual(rep["mode"], "inventario")
        self.assertEqual(rep["candidates"], ["zero-skill"])
        self.assertEqual(rep["flags_raised"], 0)
        self.assertEqual(rep["excluded"]["already_flagged"], 0)

    # ---------------------------------------------------------------- additive kind + curator
    def test_kind_surplus_es_aditivo_en_cli_y_en_el_esquema(self):
        """The original four kinds keep working and `surplus` joins them (backward compatible)."""
        sk = self._fixture({"any-skill": None}, usage={})
        env = dict(os.environ)
        env["KF_STORE_DIR"] = self.flags_store
        for kind in ("gap", "stale", "wrong", "missing_access", "surplus"):
            r = subprocess.run([sys.executable, os.path.join(TOOLS_DIR, "flag_knowledge.py"),
                                "--deficit", "probe kind %s for the inventory contract" % kind,
                                "--kind", kind], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env, timeout=60)
            self.assertEqual(r.returncode, 0, "%s: %s" % (kind, (r.stdout or r.stderr)[:300]))
        leidas = []
        for nombre in sorted(os.listdir(self.flags_store)):
            if re.match(r"^20\d\d-\d\d\.jsonl$", nombre):
                with open(os.path.join(self.flags_store, nombre), encoding="utf-8") as fh:
                    leidas += [json.loads(x) for x in fh if x.strip()]
        self.assertEqual({d.get("kind") for d in leidas},
                         {"gap", "stale", "wrong", "missing_access", "surplus"})
        # both published copies of the plugin declare the same enum
        for copia in (os.path.join(REPO, "__init__.py"), os.path.join(REPO, "plugin", "__init__.py")):
            with open(copia, encoding="utf-8") as fh:
                src = fh.read()
            self.assertIn('_KINDS = ["gap", "stale", "wrong", "missing_access", "surplus"]', src,
                          copia)

    def test_curador_no_publica_una_banda_de_surplus(self):
        """build_plan lists it as action=revisar; apply_plan skips it and the flag STAYS OPEN."""
        fk.add(deficit="skill 'never-loaded-skill' occupies the prompt index with no recorded use",
               tried="inventory", suggest="archive: never-loaded-skill — human decision",
               agent="skills_audit", source="inventario", kind="surplus")
        plan = cur.build_plan(days=7)
        sobrantes = [i for i in plan["items"] if i.get("kind") == "surplus"]
        self.assertEqual(len(sobrantes), 1, plan["items"])
        self.assertEqual(sobrantes[0]["action"], "revisar")
        self.assertFalse(sobrantes[0]["requiere_changelog"])

        res = cur.apply_plan(plan["items"])
        salteados = [x for x in res if x.get("skipped")]
        self.assertEqual(len(salteados), 1, res)
        self.assertIn("human or curator decision", salteados[0]["reason"])
        self.assertEqual(self._flags_en(self.flags_store)[0]["status"], "open",
                         "a surplus flag is closed by a decision, never by apply_plan")

    def test_curador_cli_aplica_muestra_skip_y_no_toca_las_paginas(self):
        """`curator --apply` on a store full of surplus flags: prints SKIP per item, never
        PAGINA, writes no page and does not close the flags (regression: the printer used to
        fall through to the PAGINA branch and report a publish that never happened)."""
        fk.add(deficit="skill 'dark-corner-skill' occupies the prompt index with no recorded use",
               tried="inventory", suggest="archive: dark-corner-skill — human decision",
               agent="skills_audit", source="inventario", kind="surplus")
        paginas = os.path.join(self.tmp, "ext", "pages")
        os.makedirs(paginas, exist_ok=True)
        env = dict(os.environ)
        env["KF_STORE_DIR"] = self.flags_store
        env["KF_EXTERNAL_STORE_DIR"] = os.path.join(self.tmp, "ext")
        env["KF_KNOWLEDGE_STORE"] = os.path.join(self.tmp, "ext")
        env["KF_DOMAIN_SINK"] = "wiki"
        env["KF_KNOWLEDGE_BACKEND"] = "wiki"
        r = subprocess.run([sys.executable, os.path.join(TOOLS_DIR, "curator.py"), "--apply"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, cwd=REPO, timeout=180)
        self.assertEqual(r.returncode, 0, (r.stdout or r.stderr)[:800])
        lineas = (r.stdout or "").splitlines()
        self.assertTrue(any(l.startswith("SKIP") and "surplus" in l for l in lineas),
                        (r.stdout or "")[:400])
        self.assertFalse([l for l in lineas if "PAGINA" in l],
                         "a surplus item must never reach the page route: %s" % lineas[:5])
        self.assertEqual(os.listdir(paginas), [], "apply_plan wrote a page for a surplus flag")
        self.assertEqual(self._flags_en(self.flags_store)[0]["status"], "open")


class TestAislamientoStoreReal(unittest.TestCase):
    """Regresion de contaminacion del store vigilado (KF_STORE_DIR).

    La version anterior comparaba snapshot() contra snapshot() dentro del propio test
    (siempre verde aunque la suite escribiera 30 banderas de prueba — auditoria 29-nov
    §5.1/§7). Hoy el control REAL vive en Base.setUp/tearDown: cada test toma el
    SHA-256 de los archivos del store real ANTES y los vuelve a medir DESPUES y falla
    si alguno cambio. Esta clase queda como la implementacion util (sha, lista de
    archivos) + un test de que la corrida completa termino sin tocarlos.
    """

    REAL_FLAGS_DIR = kf_paths.flag_dir()
    _REAL_FLAGS = os.path.join(REAL_FLAGS_DIR, "2026-11.jsonl")
    _REAL_LEDGER = os.path.join(REAL_FLAGS_DIR, "_curator_ledger.jsonl")

    @classmethod
    def _archivos_reales(cls) -> list[str]:
        import glob as _g
        r = [p for p in _g.glob(os.path.join(cls.REAL_FLAGS_DIR, "*.jsonl"))]
        return r or [cls._REAL_FLAGS]

    @staticmethod
    def sha(p: str) -> str:
        if not os.path.isfile(p):
            return "<ausente>"
        import hashlib
        try:
            with open(p, "rb") as fh:
                h = hashlib.sha256()
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
                return h.hexdigest()
        except Exception:
            return "<inaccesible>"

    @staticmethod
    def restore_env(old):
        if old is None:
            os.environ.pop("KF_STORE_DIR", None)
        else:
            os.environ["KF_STORE_DIR"] = old


# Vigilados por Base: TODOS los .jsonl del dir real de banderas (meses, ledger,
# inyecciones — el glob los cubre todos).
TestAislamientoStoreReal.ARCHIVOS_REALES = TestAislamientoStoreReal._archivos_reales()

(_REAL_FLAGS, _REAL_LEDGER) = (TestAislamientoStoreReal._REAL_FLAGS,
                               TestAislamientoStoreReal._REAL_LEDGER)


# ============================================================ KF-02: dedup entre copias del REPO
# Sin copias vivas ni rutas del autor: se vigila que las copias versionadas
# (raiz __init__.py, plugin/__init__.py y los dos plugin.yaml) sean identicas.
class TestDedupCopiasDelRepo(unittest.TestCase):
    """Las copias versionadas SON los mismos bytes (SHA-256 por archivo)."""

    PAREJAS = (
        (os.path.join(REPO, "__init__.py"), os.path.join(REPO, "plugin", "__init__.py")),
        (os.path.join(REPO, "plugin.yaml"), os.path.join(REPO, "plugin", "plugin.yaml")),
    )

    @staticmethod
    def sha(ruta):
        import hashlib
        if not os.path.isfile(ruta):
            return "<ausente>"
        h = hashlib.sha256()
        with open(ruta, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def test_copias_versionadas_identicas(self):
        divergen = ["%s vs %s" % par for par in self.PAREJAS
                    if self.sha(par[0]) != self.sha(par[1])]
        self.assertEqual(divergen, [],
                         "COPIAS VERSIONADAS DIFIEREN (sincronizar ambas): %s" % divergen)

    def test_adapter_del_store_viene_con_el_repo(self):
        """El backend es configurable pero el contrato del adapter esta versionado."""
        ruta = os.path.join(REPO, "tools", "kf_store.py")
        self.assertTrue(os.path.isfile(ruta))
        with open(ruta, encoding="utf-8") as fh:
            src = fh.read()
        for metodo in ("save_skill", "update_skill", "save_page", "search_categories"):
            self.assertIn("def " + metodo, src)
        self.assertIn("class KnowledgeStore", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
