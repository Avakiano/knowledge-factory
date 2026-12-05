# -*- coding: utf-8 -*-
"""Regresiones de los hallazgos de la auditoria 29-nov-2026 (veredicto BLOCK).

Cada clase ataca un hallazgo puntual:
- TestResolveConservaHistorial : R1 — knowledge_resolve NO borra banderas resueltas;
                                  reescritura atomica de un solo mes; ts inexistente
                                  => success=false (ya no falso positivo).
- TestCierreSoloSiPublicacion  : R6 — apply_plan NUNCA cierra si la publicacion fallo.
- TestSlugFechaCompleta        : R4 — dos banderas a la misma hora en dias distintos
                                  ya no caen al mismo archivo.
- TestRuteoSkillExplicito      : R5 — build_plan emite action 'skill' para
                                  suggest "skill:<nombre>" y kind stale, y apply_plan
                                  parchea la skill citada (ya no codigo muerto ni pagina).
- TestDeDupCopiasDelRepo       : copias versionadas del plugin identicas (sin copias vivas).

Marco: unittest de la stdlib. Igual que test_kf.py: TODO test escribe SOLO en
tempdir (fk.STORE apunta a tempdir y se restaura en tearDown).
"""
import tests  # noqa: F401 — aislamiento de la suite
import datetime
import filecmp
import importlib.util
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_REPO = os.path.join(REPO, "tools")
PLUGIN_REPO = os.path.join(REPO, "plugin")
REPO_ROOT_INIT = os.path.join(REPO, "__init__.py")

sys.path.insert(0, TOOLS_REPO)
import flag_knowledge as fk      # noqa: E402  (repo = bytes fuente)
import curator as cur            # noqa: E402


class Base(unittest.TestCase):
    """tempdir por test; fk.STORE y TODAS las rutas del curador apuntando a tempdir.

    LECCION DE ESTE RUN (rastreable en el historial): un Base que parchea solo
    fk.STORE deja cur.SKILLS_DIR/EXTERNAL_STORE/LEDGER calientes apuntando al REAL, y un test
    de ruteo termino escribiendo paginas + commits en el store externo real. Desde
    aqui: SKILLS_DIR, LEDGER y EXTERNAL_STORE SIEMPRE al tempdir, sin excepcion.
    """

    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="kfa-")
        self.tmp = self._td.name
        self.flags_store = os.path.join(self.tmp, "flags")
        os.makedirs(self.flags_store, exist_ok=True)
        self.skills_dir = os.path.join(self.tmp, "skills")
        os.makedirs(self.skills_dir, exist_ok=True)
        self.external_dir = os.path.join(self.tmp, "external-store")
        os.makedirs(os.path.join(self.external_dir, "pages"), exist_ok=True)
        self._patches = []
        self._fijar(fk, "STORE", self.flags_store)
        self._fijar(cur, "SKILLS_DIR", self.skills_dir)
        self._fijar(cur, "LEDGER", os.path.join(self.flags_store, "_curator_ledger.jsonl"))
        self._fijar(cur, "EXTERNAL_STORE", self.external_dir)

    def tearDown(self):
        for mod, attr, old in reversed(self._patches):
            setattr(mod, attr, old)
        self._td.cleanup()

    def _fijar(self, mod, attr, val):
        self._patches.append((mod, attr, getattr(mod, attr)))
        setattr(mod, attr, val)

    def _add(self, deficit, ts=None, kind="gap", status="open", suggest=""):
        rec = {"ts": ts or datetime.datetime.now().isoformat(timespec="seconds"),
               "kind": kind, "deficit": deficit, "suggest": suggest,
               "agent": "Test", "status": status}
        hoy = datetime.datetime.now().strftime("%Y-%m") + ".jsonl"
        with open(os.path.join(self.flags_store, hoy), "a", encoding="utf-8",
                  newline="\n") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def _cargar_plugin(self):
        """Carga plugin/__init__.py del REPO, fresco por test, con dir de flags propio."""
        spec = importlib.util.spec_from_file_location(
            "kf_plugin_repo", os.path.join(PLUGIN_REPO, "__init__.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # kf_paths es caliente: durante la llamada manda KF_FLAG_DIR; se restaura
        # al terminar el test via addCleanup.
        vieja = os.environ.get("KF_STORE_DIR")
        self.addCleanup(self._restaurar_env, vieja)
        os.environ["KF_STORE_DIR"] = self.flags_store
        return mod

    @staticmethod
    def _restaurar_env(vieja):
        if vieja is None:
            os.environ.pop("KF_STORE_DIR", None)
        else:
            os.environ["KF_STORE_DIR"] = vieja


# ================================================================ R1: historial
class TestResolveConservaHistorial(Base):
    def test_no_borra_banderas_resueltas_previas(self):
        """El bug medido en la sonda P2: 2 lineas (1 open + 1 resolved) quedaban en 1.
        Regresion: TODAS las lineas del mes sobreviven."""
        self._add("bandera abierta para resolver", ts="2026-11-29T10:00:00")
        self._add("bandera ya resuelta y conservada", ts="2026-11-29T09:00:00",
                  status="resolved")
        mod = self._cargar_plugin()
        resp = mod.knowledge_resolve({"ts": ["2026-11-29T10:00:00"],
                                      "motivo": "aplicado", "destino": "pagina: prova.md"})
        self.assertTrue(resp["success"], resp)
        self.assertEqual(resp["resolved"], 1)
        hoy = datetime.datetime.now().strftime("%Y-%m") + ".jsonl"
        lineas = [json.loads(l) for l in open(os.path.join(self.flags_store, hoy),
                                              encoding="utf-8") if l.strip()]
        self.assertEqual(len(lineas), 2,
                         "una bandera RESUELTA fue borrada (hay %d lineas)" % len(lineas))
        por_ts = {r["ts"]: r for r in lineas}
        self.assertEqual(por_ts["2026-11-29T09:00:00"]["status"], "resolved")
        self.assertEqual(por_ts["2026-11-29T10:00:00"]["status"], "resolved")

    def test_contrato_unico_de_cierre(self):
        """Campos canonicos (docs/CONTRACT-KF.md §3.4) presentes + alias intactos."""
        self._add("bandera con contrato de cierre unico", ts="2026-11-29T10:00:00")
        mod = self._cargar_plugin()
        resp = mod.knowledge_resolve({"ts": ["2026-11-29T10:00:00"],
                                      "motivo": "m", "destino": "skill: demo",
                                      "agent": "curator"})
        self.assertTrue(resp["success"], resp)
        hoy = datetime.datetime.now().strftime("%Y-%m") + ".jsonl"
        d = json.loads(open(os.path.join(self.flags_store, hoy),
                            encoding="utf-8").readlines()[-1])
        for campo in ("resolved_at", "resolved_by", "resolution", "resolution_target"):
            self.assertIn(campo, d, "falta el campo canonico %s" % campo)
        self.assertEqual(d["resolution_target"], "skill: demo")
        self.assertEqual(d["resolved_by"], "curator")
        self.assertEqual(d["status"], "resolved")

    def test_ts_inexistente_da_success_false(self):
        """Falso positivo de la sonda P2: ts que no existe => success=false, resolved=0."""
        self._add("bandera real que no se pide", ts="2026-11-29T10:00:00")
        mod = self._cargar_plugin()
        resp = mod.knowledge_resolve({"ts": ["2026-05-05T05:05:05"]})
        self.assertFalse(resp["success"])
        self.assertEqual(resp["resolved"], 0)
        self.assertIn("ninguna bandera abierta", resp["error"])

    def test_ledger_e_inyecciones_nunca_se_reescriben(self):
        """Los no-banderas del mismo dir quedan byte a byte iguales, sin .tmp colgado."""
        led = os.path.join(self.flags_store, "_curator_ledger.jsonl")
        inj = os.path.join(self.flags_store, "inyecciones-2026-11.jsonl")
        with open(led, "w", encoding="utf-8") as fh:
            fh.write('{"ts": "x", "accion": "patch"}\n')
        with open(inj, "w", encoding="utf-8") as fh:
            fh.write('{"ts": "y", "banderas_abiertas": 0}\n')
        self._add("resolver con ledger al lado", ts="2026-11-29T10:00:00")
        mod = self._cargar_plugin()
        mod.knowledge_resolve({"ts": ["2026-11-29T10:00:00"]})
        self.assertEqual(open(led, encoding="utf-8").read(), '{"ts": "x", "accion": "patch"}\n')
        self.assertEqual(open(inj, encoding="utf-8").read(),
                         '{"ts": "y", "banderas_abiertas": 0}\n')
        self.assertEqual([n for n in os.listdir(self.flags_store) if n.endswith(".tmp")],
                         [], "queda un .tmp: la reescritura no fue atomica")

    def test_meses_otros_quedan_intactos(self):
        """Resolver una bandera del mes actual NO reescribe el archivo de otro mes."""
        mes_pasado = os.path.join(self.flags_store, "2026-10.jsonl")
        with open(mes_pasado, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"ts": "2026-10-01T00:00:00", "status": "open",
                                 "deficit": "vieja"}) + "\n")
        antes = open(mes_pasado, "rb").read()
        self._add("actual", ts="2026-11-29T10:00:00")
        mod = self._cargar_plugin()
        mod.knowledge_resolve({"ts": ["2026-11-29T10:00:00"]})
        self.assertEqual(open(mes_pasado, "rb").read(), antes,
                         "se reescribio el archivo de otro mes de mas")


# ================================================================ R6: cierre
class TestCierreSoloSiPublicacion(Base):
    def test_skill_fallo_escritura_no_cierra(self):
        """SKILL.md read-only: la escritura falla, la bandera SIGUE open y el
        resultado explica porque (campo 'cierre')."""
        rec = self._add("bandera cuya skill esta protegida")
        d = os.path.join(self.tmp, "skills", "protegida")
        os.makedirs(d)
        skill = os.path.join(d, "SKILL.md")
        with open(skill, "w", encoding="utf-8") as fh:
            fh.write("# top\n")
        os.chmod(skill, 0o444)
        try:
            item = {"flag_ts": rec["ts"], "kind": "gap", "deficit": "algo",
                    "tried": "", "target": "skill: protegida", "action": "skill"}
            res = cur.apply_plan([item], dry_run=False)
            self.assertFalse(res[0].get("resuelta"),
                             "se cerro con publicacion fallida: %s" % res)
            self.assertIn("cierre", res[0])
            vistas = [r for r in fk.load(30) if r.get("ts") == rec["ts"]]
            self.assertEqual(vistas[0]["status"], "open",
                             "se cerro una bandera cuyo parche FALLO")
        finally:
            os.chmod(skill, 0o644)

    def test_skill_ok_cierra_con_contrato(self):
        """Ruta feliz: cierre con los campos canonicos del contrato §3.4."""
        rec = self._add("bandera cerrada tras parche ok")
        d = os.path.join(self.tmp, "skills", "abierta")
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("# todo\n")
        item = {"flag_ts": rec["ts"], "kind": "gap", "deficit": "algo concreto",
                "tried": "", "target": "skill: abierta", "action": "skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertTrue(res[0].get("resuelta"), res)
        vistas = [r for r in fk.load(30) if r.get("ts") == rec["ts"]][0]
        self.assertEqual(vistas["status"], "resolved")
        self.assertEqual(vistas["resolution_target"], "skill: abierta")
        self.assertEqual(vistas["resolved_by"], "curator")
        self.assertIn("resolved_at", vistas)

    def test_marcar_resuelta_tambien_usa_el_contrato_unico(self):
        """El curador y la tool/CLI escriben el MISMO conjunto de campos."""
        rec = self._add("bandera para marcar con contrato")
        cur._marcar_resuelta(rec["ts"], "pagina: mitad.md", by="curator", motivo="m")
        vistas = [r for r in fk.load(30) if r.get("ts") == rec["ts"]][0]
        self.assertEqual(vistas["resolution_target"], "pagina: mitad.md")
        self.assertEqual(vistas["resolved_destino"], "pagina: mitad.md")  # alias
        self.assertEqual(vistas["resolved_at"], vistas["resolved_ts"])    # alias
        self.assertEqual(vistas["resolved_by"], "curator")


# ================================================================ R4: slug
class TestSlugFechaCompleta(Base):
    def test_mismo_hhmmss_en_dias_distintos_da_slugs_distintos(self):
        """Systematic collision when two days share the same time-of-day suffix."""
        a = cur._slug("consolidar en una sola leccion dentro de hermes-turn-health",
                      "2026-11-28T01:40:21")
        b = cur._slug("consolidar en una sola leccion dentro de hermes-turn-health",
                      "2026-11-29T01:40:21")
        self.assertNotEqual(a, b, "colision de slug: HHMMSS sin fecha volveria a pasar")
        self.assertIn("20261128", a)
        self.assertIn("20261129", b)

    def test_slug_sobrevive_ts_vacio_o_malformado(self):
        """ts vacio/None/malformado no rompe ni produce slug colgante."""
        for ts in ("", None, "no-un-ts"):
            a = cur._slug("algo de pagina", ts)
            self.assertNotIn("bandera-", a, ts)

    def test_ts_solo_hhmmss_no_devuelve_slug_de_colision(self):
        """A time-only truncated suffix cannot revive the collision."""
        slug = cur._slug("consolidar en hermes-turn-health", "014021")
        self.assertIn(datetime.datetime.now().strftime("%Y%m%d"), slug, slug)
        self.assertNotEqual(slug, "consolidar-en-hermes-turn-health-014021")

    def test_dos_corridas_mismo_dia_son_distintas(self):
        """Aceptacion KF-03: misma dia, 1 segundo de diferencia, slugs distintos."""
        a = cur._slug("la misma bandera", "2026-11-29T01:40:21")
        b = cur._slug("la misma bandera", "2026-11-29T01:40:22")
        self.assertNotEqual(a, b)
        self.assertIn("20261129T014021", a)
        self.assertIn("20261129T014022", b)


# ================================================================ R4b: pagina
class TestPaginaUnSoloFrontmatter(Base):
    def test_reaplicar_no_inyecta_segundo_frontmatter_ni_cuerpo(self):
        """apply_plan sobre un slug existente anexa la referencia de la bandera,
        NO un documento completo (causa del doble frontmatter del 29-nov)."""
        self._fijar(cur, "KF_DOMAIN_SINK", "markdown")
        self._fijar(cur, "KF_KNOWLEDGE_DIR", self.external_dir)
        item = {"flag_ts": "2026-11-29T01:40:21", "kind": "gap",
                "deficit": "leccion duplicada en hermes-turn-health",
                "tried": "", "target": "consolidar en hermes-turn-health"}
        cur.apply_plan([item])   # crea la pagina
        cur.apply_plan([item])   # se reaplica la MISMA bandera
        carpeta = os.path.join(self.external_dir, "wiki", "concepts")
        pages = [n for n in os.listdir(carpeta) if n.endswith(".md")]
        self.assertEqual(len(pages), 1, pages)
        texto = open(os.path.join(carpeta, pages[0]), encoding="utf-8").read()
        self.assertEqual(texto.count("---\n"), 2,
                         "doble frontmatter inyectado: %s" % texto[:200])
        self.assertEqual(texto.count("# leccion duplicada"), 1,
                         "cuerpo duplicado: %s" % texto[:200])


# ================================================================ R5: ruteo
class TestRuteoSkillExplicito(Base):
    def test_suggest_skill_formato_emite_action_skill(self):
        self._add("duplicados en la skill", kind="stale",
                  suggest="skill:mi-skill — consolidar", ts="2026-11-29T02:00:00")
        plan = cur.build_plan(30)
        self.assertEqual(len(plan["items"]), 1)
        self.assertEqual(plan["items"][0]["action"], "skill")

    def test_kind_stale_sin_destino_emite_action_skill(self):
        self._add("conocimiento obsoleto", kind="stale", ts="2026-11-29T02:01:00")
        plan = cur.build_plan(30)
        self.assertEqual(plan["items"][0]["action"], "skill")

    def test_kind_gap_sigue_siendo_crear(self):
        self._add("hueco de conocimiento nuevo", kind="gap", ts="2026-11-29T02:01:30")
        plan = cur.build_plan(30)
        self.assertEqual(plan["items"][0]["action"], "crear")

    def test_target_skill_resuelve_skill_por_nombre_y_no_pagina(self):
        """'skill:<nombre>' (con guion largo + texto tras el nombre) parchea la
        SKILL.md citada; no crea pagina en el store externo."""
        _ = self._add("bandera con target skill explicito", ts="2026-11-29T02:02:00")
        d = os.path.join(self.tmp, "skills", "abierta2")
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: abierta2\n---\n# todo\n")
        item = {"flag_ts": "2026-11-29T02:02:00", "kind": "stale",
                "deficit": "deficit ruteo explicito",
                "tried": "", "target": "skill:abierta2 — consolidar duplicados",
                "action": "skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertIn("skill", res[0],
                      "se creo PAGINA cuando el target era 'skill: <nombre>': %s" % res)
        self.assertNotIn("page", res[0])
        with open(os.path.join(d, "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("## Leccion curada", fh.read())

    def test_target_skill_inexistente_cae_a_pagina(self):
        """anti-sprawl: si la skill no existe, pagina en el store externo (humano decide)."""
        self._add("bandera con skill inexistente", ts="2026-11-29T02:03:00")
        item = {"flag_ts": "2026-11-29T02:03:00", "kind": "stale",
                "deficit": "deficit sin skill existente abcdef",
                "tried": "", "target": "skill:no-existe-esta",
                "action": "skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertIn("page", res[0], res)


# ==================================================== KF-07: bucle del curador de duplicados
class TestBucleDuplicados(Base):
    """Una bandera de duplicados NUNCA debe escribir una leccion dentro de la skill
    que origeno la bandera: esa leccion es otro duplicado y el bucle no cierra.

    Fixture inventada en tempdir, sin nombres ni archivos reales del arbol de skills.
    """

    SKILL = "fixture-duplicados"
    TS = "2026-12-05T03:00:00"

    def _flag(self):
        """Bandera identica en forma a la que skills_audit.py --flag levanta hoy."""
        rec = {"ts": self.TS, "kind": "stale",
               "deficit": "The skill %s has 10 duplicated lessons (20 repeated lines): the "
                          "same lesson written more than once, probably by two writing loops."
                          % self.SKILL,
               "tried": "read the file modified today",
               "suggest": "skill:%s — consolidate the duplicated lessons in a single one "
                          "inside this skill" % self.SKILL,
               "agent": "skills_audit", "status": "open"}
        with open(os.path.join(self.flags_store, "2026-12.jsonl"), "a",
                  encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def _skill(self):
        d = os.path.join(self.skills_dir, self.SKILL)
        os.makedirs(d, exist_ok=True)
        ruta = os.path.join(d, "SKILL.md")
        with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("---\nname: %s\n---\n# fixture\n" % self.SKILL)
        return ruta

    def test_build_plan_marca_revisar_cuando_suggest_apunta_a_la_propia_skill(self):
        """El deficit y el suggest citan la misma skill: accion 'revisar', no 'skill'."""
        self._flag()
        plan = cur.build_plan(30)
        self.assertEqual(len(plan["items"]), 1, plan)
        self.assertEqual(plan["items"][0]["action"], "revisar",
                         "un duplicado apuntando a su propia skill no debe parchearla")
        self.assertFalse(plan["items"][0]["requiere_changelog"])

    def test_apply_plan_saltea_la_bandera_y_no_escribe_en_la_skill(self):
        """apply_plan no escribe bloque 'Leccion curada' ni cierra la bandera."""
        ruta = self._skill()
        self._flag()
        antes = os.path.getsize(ruta)
        plan = cur.build_plan(30)
        res = cur.apply_plan(plan["items"], dry_run=False)
        self.assertEqual(len(res), 1, res)
        self.assertTrue(res[0].get("skipped"), res)
        self.assertEqual(os.path.getsize(ruta), antes, "la skill crecio: bucle abierto")
        with open(ruta, encoding="utf-8") as fh:
            self.assertNotIn("## Leccion curada", fh.read())
        filas = []
        for nombre in sorted(os.listdir(self.flags_store)):
            if nombre.endswith(".jsonl"):
                with open(os.path.join(self.flags_store, nombre), encoding="utf-8") as fh:
                    filas += [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(filas[0]["status"], "open",
                         "apply_plan cerro una bandera que no aplico")

    def test_dos_corridas_del_auditor_no_incrementan_bloques_ni_tamano(self):
        """Regla de aceptacion: repetir build+apply sobre duplicados conocidos es idempotente."""
        ruta = self._skill()
        self._flag()
        antes = os.path.getsize(ruta)
        for _ in range(2):
            cur.apply_plan(cur.build_plan(30)["items"], dry_run=False)
        with open(ruta, encoding="utf-8") as fh:
            texto = fh.read()
        self.assertEqual(texto.count("## Leccion curada"), 0, texto)
        self.assertEqual(os.path.getsize(ruta), antes)

    def test_apply_plan_saltea_tambien_si_recibe_un_item_envenenado(self):
        """Defensa en profundidad: un plan viejo con action='skill' tampoco escribe."""
        ruta = self._skill()
        antes = os.path.getsize(ruta)
        item = {"flag_ts": self.TS, "kind": "stale", "action": "skill",
                "deficit": "The skill fixture-duplicados has 10 duplicated lessons",
                "tried": "read the file modified today",
                "target": "skill:fixture-duplicados — consolidate the duplicated lessons "
                          "in a single one inside this skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertTrue(res[0].get("skipped"), res)
        self.assertEqual(os.path.getsize(ruta), antes)

    def test_skill_distinta_sigue_parcheandose(self):
        """No se rompe el ruteo valido: una bandera hacia OTRA skill si escribe."""
        self._add("hueco procedimental en otra skill", ts="2026-12-05T04:00:00",
                  kind="stale", suggest="skill:otra-skill — documentar")
        d = os.path.join(self.skills_dir, "otra-skill")
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: otra-skill\n---\n# otra\n")
        plan = cur.build_plan(30)
        self.assertEqual(plan["items"][0]["action"], "skill")
        res = cur.apply_plan(plan["items"], dry_run=False)
        self.assertIn("skill", res[0], res)
        with open(os.path.join(d, "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("## Leccion curada", fh.read())


# ================================================================ R2: copias versionadas
class TestDeDupCopiasDelRepo(Base):
    """Las copias del plugin que viven en el repo SON los mismos bytes."""

    def test_copias_versionadas_iguales(self):
        pares = ((REPO_ROOT_INIT, os.path.join(PLUGIN_REPO, "__init__.py")),
                 (os.path.join(REPO, "plugin.yaml"),
                  os.path.join(PLUGIN_REPO, "plugin.yaml")))
        for a, b in pares:
            self.assertTrue(os.path.isfile(b), "no existe %s" % b)
            self.assertTrue(filecmp.cmp(a, b, shallow=False), "DIFIEREN: %s vs %s" % (a, b))


if __name__ == "__main__":
    unittest.main(verbosity=2)
