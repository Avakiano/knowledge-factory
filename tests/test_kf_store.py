# -*- coding: utf-8 -*-
"""Adapter del store: mismo contrato, backends distintos, cero memoria asumida."""
import tests  # noqa: F401 — aislamiento de la suite
import json
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import curator as cur      # noqa: E402
import flag_knowledge as fk  # noqa: E402
import kf_store            # noqa: E402


class Resp:
    def __init__(self, rc=0, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="kf-store-")
        self.tmp = self.td.name
        self.skills = os.path.join(self.tmp, "skills")
        os.makedirs(self.skills, exist_ok=True)
        self.flags = os.path.join(self.tmp, "flags")
        os.makedirs(self.flags, exist_ok=True)

    def tearDown(self):
        self.td.cleanup()

    def _fijar(self, mod, attr, val):
        viejo = getattr(mod, attr)
        setattr(mod, attr, val)
        self.addCleanup(setattr, mod, attr, viejo)


class Fabrica(Base):
    def test_backends_y_alias(self):
        self.assertEqual(kf_store.normalizar_backend(kf_store.EXTERNAL_BACKEND), kf_store.EXTERNAL_BACKEND)
        for alias in ("wiki", "markdown", "filesystem", "fs", "llm-wiki"):
            self.assertEqual(kf_store.normalizar_backend(alias), "wiki")
        self.assertIsInstance(kf_store.build_store(kf_store.EXTERNAL_BACKEND, self.tmp, self.skills),
                              kf_store.RepositoryStore)
        self.assertIsInstance(kf_store.build_store("wiki", self.tmp, self.skills),
                              kf_store.FileSystemWikiStore)

    def test_backend_desconocido_falla_cerrado(self):
        with self.assertRaises(ValueError):
            kf_store.normalizar_backend("postgres")

    def test_protocolo_expone_los_metodos_del_curador(self):
        for nombre in ("save_skill", "update_skill", "save_page", "search_categories", "search"):
            self.assertTrue(callable(getattr(kf_store.KnowledgeStore, nombre, None)), nombre)


class Wiki(Base):
    def setUp(self):
        super().setUp()
        self.store = kf_store.FileSystemWikiStore(self.tmp, self.skills)

    def test_pagina_con_frontmatter_compatible_con_llm_wiki(self):
        res = self.store.save_page("saldo hts", "# Saldo HTS\n", category="concepts",
                                   source="2026-11-30T00:00:00", title="Saldo HTS")
        self.assertTrue(res["publicado"])
        self.assertTrue(res["nuevo"])
        path = res["page"]
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(path.replace("\\", "/").endswith("/wiki/concepts/saldo-hts.md"))
        texto = open(path, encoding="utf-8").read()
        self.assertTrue(texto.startswith("---\n"))
        for campo in ("type: concepts", "title: Saldo HTS", "venture:",
                      "status: active", "sources:", "updated:"):
            self.assertIn(campo, texto)
        self.assertEqual(texto.count("---\n"), 2, "un solo bloque de frontmatter")

    def test_reaplicar_no_duplica_frontmatter(self):
        item = {"slug": "pagina unica", "contenido": "# Pagina\n"}
        self.store.save_page(item["slug"], item["contenido"], source="ts-1")
        self.store.save_page(item["slug"], item["contenido"], source="ts-2")
        texto = open(self.store.path_for(item["slug"]), encoding="utf-8").read()
        self.assertEqual(texto.count("---\n"), 2)
        self.assertIn("ts-1", texto)
        self.assertIn("ts-2", texto)

    def test_categorias_y_busqueda(self):
        self.assertIn("concepts", self.store.search_categories() or ["concepts"])
        self.store.save_page("retencion de evidencia", "# Retencion\n", category="concepts")
        os.makedirs(os.path.join(self.tmp, "wiki", "ops"), exist_ok=True)
        self.assertIn("ops", self.store.search_categories())
        encontrados = self.store.search("retencion")
        self.assertEqual(len(encontrados), 1)
        self.assertTrue(encontrados[0]["path"].endswith(".md"))

    def test_skills_save_y_update(self):
        creada = self.store.save_skill("-mi-skill-", "## Leccion\n")
        self.assertTrue(creada["escrito"])
        ruta = os.path.join(self.skills, "mi-skill", "SKILL.md")
        self.assertTrue(os.path.isfile(ruta))
        self.assertIn("name: mi-skill", open(ruta, encoding="utf-8").read())
        actualizada = self.store.update_skill("mi-skill", "<!-- kf:ts -->\n")
        self.assertTrue(actualizada["escrito"])
        self.assertIn("<!-- kf:ts -->", open(ruta, encoding="utf-8").read())
        # idempotente
        self.assertFalse(self.store.update_skill("mi-skill", "<!-- kf:ts -->\n")["escrito"])


class ExternalStore(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "pages"), exist_ok=True)

    def test_sin_pages_dir_falla_cerrado(self):
        store = kf_store.RepositoryStore(os.path.join(self.tmp, "vacio"), self.skills)
        self.assertIn("error", store.save_page("x", "# x"))

    def test_solo_publica_si_commit_y_sync_ok(self):
        for commit_rc, sync_rc, esperado in ((0, 0, True), (1, 0, False), (0, 1, False)):
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, "pages"), exist_ok=True)
                store = kf_store.RepositoryStore(d, self.skills)
                store.runner = lambda cmd, **kw: Resp(
                    commit_rc if "commit" in cmd else sync_rc if "sync" in cmd else 0)
                res = store.save_page("pagina %d %d" % (commit_rc, sync_rc), "# x")
                self.assertEqual(res["publicado"], esperado, res)
                self.assertEqual(res["commit"], commit_rc == 0)


class CuradorConAdapter(Base):
    def test_backend_wiki_escribe_pagina_y_cierra_sin_git(self):
        store_root = os.path.join(self.tmp, "wiki-store")
        self._fijar(cur, "KF_KNOWLEDGE_BACKEND", "wiki")
        self._fijar(cur, "KF_KNOWLEDGE_STORE", store_root)
        self._fijar(fk, "STORE", self.flags)
        rec = fk.add("Falta la pagina de retencion de evidencia", suggest="concepts: retencion")
        item = {"flag_ts": rec["ts"], "kind": "gap", "deficit": rec["deficit"],
                "tried": "", "target": "retencion de evidencia", "action": "crear"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertEqual(len(res), 1, res)
        self.assertTrue(res[0].get("resuelta"), res)
        self.assertEqual(res[0].get("sink"), "wiki")
        self.assertIsNone(res[0].get("commit"))
        self.assertTrue(os.path.isfile(res[0]["page"]))
        vistos = [r for r in fk.load(30) if r["ts"] == rec["ts"]]
        self.assertEqual(vistos[0]["status"], "resolved")

    def test_backend_wiki_parchea_skill_existente(self):
        store_root = os.path.join(self.tmp, "wiki-store")
        self._fijar(cur, "KF_KNOWLEDGE_BACKEND", "wiki")
        self._fijar(cur, "KF_KNOWLEDGE_STORE", store_root)
        self._fijar(cur, "SKILLS_DIR", self.skills)
        self._fijar(fk, "STORE", self.flags)
        carpeta = os.path.join(self.skills, "mi-skill")
        os.makedirs(carpeta, exist_ok=True)
        ruta = os.path.join(carpeta, "SKILL.md")
        with open(ruta, "w", encoding="utf-8") as fh:
            fh.write("---\nname: mi-skill\n---\n# Mi skill\n")
        rec = fk.add("Actualizar mi skill con una leccion", kind="stale",
                     suggest="skill: mi-skill")
        item = {"flag_ts": rec["ts"], "kind": "stale", "deficit": rec["deficit"],
                "tried": "", "target": "skill: mi-skill", "action": "skill"}
        res = cur.apply_plan([item], dry_run=False)
        self.assertTrue(res[0].get("resuelta"), res)
        self.assertIn("## Leccion curada", open(ruta, encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
