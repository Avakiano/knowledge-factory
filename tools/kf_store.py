# -*- coding: utf-8 -*-
"""kf_store.py — adapter del destino del conocimiento.

El plugin/curador NO sabe donde vive el conocimiento: solo habla con este
protocolo. Dos implementaciones incluidas:

  * RepositoryStore    -> pages en un repo + sync del store externo (backend externo)
  * FileSystemWikiStore -> wiki de markdown con frontmatter compatible con
                           llm-wiki (backend "wiki", alias "markdown")

Un tercer sistema futuro solo tiene que implementar KnowledgeStore. Config:

  KF_KNOWLEDGE_BACKEND = wiki | external (backend de repositorio opcional)
  KF_KNOWLEDGE_STORE   = raiz del store (repo externo o raiz de la wiki)
  KF_STORE_SYNC_BIN    = CLI de sync del backend externo (default: EXTERNAL_BACKEND)
  KF_WIKI_VENTURE      = venture del frontmatter wiki (default "infra")
  KF_SKILLS_DIR        = arbol de skills que se pueden parchear
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
from typing import Any, Protocol

import kf_paths

# Unico identificador del backend de repositorio externo (integrador opcional).
EXTERNAL_BACKEND = "gbrain"

_CATEGORIAS_WIKI = ("people", "companies", "ops", "architecture", "entities",
                    "concepts", "comparisons", "syntheses")


class KnowledgeStore(Protocol):
    """Contrato unico: cualquier backend nuevo implementa estos metodos."""

    name: str
    root: str

    def save_skill(self, nombre: str, contenido: str, source: str = "") -> dict:
        ...

    def update_skill(self, nombre: str, contenido: str, source: str = "") -> dict:
        ...

    def save_page(self, slug: str, contenido: str, category: str = "concepts",
                  source: str = "", title: str = "") -> dict:
        ...

    def search_categories(self) -> list[str]:
        ...

    def search(self, query: str, limit: int = 10) -> list[dict]:
        ...


def _hoy() -> str:
    return datetime.date.today().isoformat()


def _frontmatter(campos: dict[str, Any]) -> str:
    """Serializa un bloque YAML simple (sin dependencias externas)."""
    Lineas = ["---"]
    for clave, valor in campos.items():
        if isinstance(valor, (list, tuple)):
            Lineas.append("%s:" % clave)
            Lineas.extend("  - %s" % v for v in valor)
        else:
            Lineas.append("%s: %s" % (clave, valor))
    Lineas.append("---")
    return "\n".join(Lineas) + "\n"


def _leer(ruta: str) -> str:
    try:
        with open(ruta, encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return ""


def _slug(texto: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (texto or "").lower()).strip("-")[:60]
    return s or "bandera"


class _BaseStore:
    """Implementacion comun: skills y busqueda local sobre markdown."""

    def __init__(self, root: str, skills_dir: str = ""):
        self.root = os.path.abspath(root or kf_paths.home())
        self.skills_dir = os.path.abspath(skills_dir or kf_paths.skills_dir())

    def _ruta_skill(self, nombre: str) -> str:
        nombre = os.path.basename(str(nombre or "skill").strip().replace("\\", "/").rstrip("/")).strip("-_")
        return os.path.join(self.skills_dir, nombre or "skill", "SKILL.md")

    def _front_skill(self, nombre: str, source: str) -> str:
        return _frontmatter({
            "name": nombre,
            "description": "Leccion curada por knowledge-factory",
            "type": "skill",
            "updated": _hoy(),
            "sources": [source or "bandera knowledge-factory"],
        })

    def save_skill(self, nombre: str, contenido: str, source: str = "") -> dict:
        """Crea una SKILL.md nueva con frontmatter; idempotente por marcador."""
        ruta = self._ruta_skill(nombre)
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        previo = _leer(ruta)
        if previo and str(contenido or "").strip() in previo:
            return {"skill": ruta, "escrito": False, "publicado": True}
        if not previo:
            cuerpo = self._front_skill(os.path.basename(os.path.dirname(ruta)), source)
        else:
            cuerpo = previo if previo.endswith("\n") else previo + "\n"
        with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(cuerpo + str(contenido or ""))
        return {"skill": ruta, "escrito": True, "publicado": True}

    def update_skill(self, nombre: str, contenido: str, source: str = "") -> dict:
        """Anexa una leccion a una SKILL.md existente; no crea skills nuevas."""
        ruta = self._ruta_skill(nombre)
        if not os.path.isfile(ruta):
            return {"skill": ruta, "escrito": False, "publicado": False,
                    "error": "no existe %s" % ruta}
        previo = _leer(ruta)
        marca = str(contenido or "").strip()
        if marca and marca in previo:
            return {"skill": ruta, "escrito": False, "publicado": True}
        if not previo.startswith("---\n"):
            nombre_carpeta = os.path.basename(os.path.dirname(ruta))
            previo = self._front_skill(nombre_carpeta, source) + previo
        with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(previo.rstrip("\n") + "\n\n" + str(contenido or "").strip() + "\n")
        return {"skill": ruta, "escrito": True, "publicado": True}

    def search_categories(self) -> list[str]:
        base = self._wiki_root() if self.name == "wiki" else os.path.join(self.root, "pages")
        if not os.path.isdir(base):
            return []
        return sorted(n for n in os.listdir(base)
                      if os.path.isdir(os.path.join(base, n)) and not n.startswith("."))

    def search(self, query: str, limit: int = 10) -> list[dict]:
        base = self._wiki_root() if self.name == "wiki" else os.path.join(self.root, "pages")
        q = (query or "").strip().lower()
        if not q or not os.path.isdir(base):
            return []
        encontrados = []
        for raiz, _, nombres in os.walk(base):
            for nombre in sorted(nombres):
                if not nombre.endswith(".md"):
                    continue
                ruta = os.path.join(raiz, nombre)
                texto = _leer(ruta)
                if q in texto.lower():
                    encontrados.append({"path": ruta, "title": nombre[:-3],
                                        "extract": texto[:200]})
                    if len(encontrados) >= limit:
                        return encontrados
        return encontrados

    def _wiki_root(self) -> str:
        return os.path.join(self.root, "wiki")


class RepositoryStore(_BaseStore):
    """Backend de repositorio externo: escribe pages, commitea y sincroniza."""

    name = EXTERNAL_BACKEND

    def __init__(self, root: str, skills_dir: str = "", runner=None):
        super().__init__(root, skills_dir)
        self.pages_dir = os.path.join(self.root, "pages")
        self.runner = runner or subprocess.run
        self.sync_bin = (os.environ.get("KF_STORE_SYNC_BIN") or EXTERNAL_BACKEND).strip()

    def path_for(self, slug: str, category: str = "") -> str:
        return os.path.join(self.pages_dir, _slug(slug) + ".md")

    def _run(self, cmd, **kw):
        """Un runner que falla (sin git/sin CLI) es un resultado, no una excepcion."""
        try:
            return self.runner(cmd, capture_output=True, text=True, **kw)
        except Exception as exc:
            class _Fallo:
                returncode = 127
                stdout = ""
                stderr = str(exc)
            return _Fallo()

    def save_page(self, slug: str, contenido: str, category: str = "concepts",
                  source: str = "", title: str = "") -> dict:
        if not os.path.isdir(self.pages_dir):
            return {"error": "no existe %s" % self.pages_dir, "publicado": False}
        path = self.path_for(slug, category)
        nuevo = not os.path.exists(path)
        if not nuevo:
            # La pagina YA tiene frontmatter: anexar solo la referencia.
            previo = _leer(path)
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                if "## Banderas adicionales" not in previo:
                    fh.write("\n## Banderas adicionales\n\n")
                fh.write("- bandera %s: %s\n" % (source, (title or slug)[:90]))
        else:
            front = _frontmatter({
                "type": "note",
                "title": title or (slug or "Conocimiento faltante")[:90],
                "source": "bandera %s" % (source or "sin-fuente"),
                "created": datetime.datetime.now().isoformat(timespec="seconds"),
            })
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(front + "\n" + contenido)
        # Publicacion: commit en el repo + sync del store externo. Solo se reporta exito
        # si AMBOS salen bien; el curador cierra la bandera con este resultado.
        self._run(["git", "-C", self.root, "add", os.path.relpath(path, self.root)])
        c = self._run(["git", "-C", self.root, "-c", "user.email=kf@localhost",
                       "-c", "user.name=knowledge-factory", "commit", "-qm",
                       "knowledge-factory: %s" % (title or slug)[:60]])
        s = self._run([self.sync_bin, "sync", "--source", "default"], timeout=600)
        commit_ok, sync_rc = c.returncode == 0, s.returncode
        return {"page": path, "nuevo": nuevo, "sink": self.name, "commit": commit_ok,
                "sync_rc": sync_rc, "publicado": commit_ok and sync_rc == 0}


class FileSystemWikiStore(_BaseStore):
    """Backend wiki: markdown con frontmatter compatible con llm-wiki.

    Categoria = subdirectorio bajo <root>/wiki (people, ops, concepts, ...).
    No git, no sync externo, no red: escribir el archivo ES publicar.
    """

    name = "wiki"

    def __init__(self, root: str, skills_dir: str = ""):
        super().__init__(root, skills_dir)
        self.wiki_root = self._wiki_root()

    def path_for(self, slug: str, category: str = "concepts") -> str:
        categoria = category if category in _CATEGORIAS_WIKI else "concepts"
        return os.path.join(self.wiki_root, categoria, _slug(slug) + ".md")

    def save_page(self, slug: str, contenido: str, category: str = "concepts",
                  source: str = "", title: str = "") -> dict:
        path = self.path_for(slug, category)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        nuevo = not os.path.exists(path)
        if not nuevo:
            previo = _leer(path)
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                if "## Banderas adicionales" not in previo:
                    fh.write("\n## Banderas adicionales\n\n")
                fh.write("- bandera %s: %s\n" % (source, (title or slug)[:90]))
        else:
            categoria = category if category in _CATEGORIAS_WIKI else "concepts"
            front = _frontmatter({
                "type": categoria,
                "title": title or (slug or "Conocimiento faltante")[:90],
                "venture": (os.environ.get("KF_WIKI_VENTURE") or "infra").strip(),
                "status": "active",
                "sources": [source or "bandera knowledge-factory"],
                "updated": _hoy(),
            })
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(front + "\n" + contenido)
        return {"page": path, "nuevo": nuevo, "sink": self.name, "commit": None,
                "sync_rc": None, "publicado": True}


def normalizar_backend(valor: str) -> str:
    """Alias markdown/filesystem/fs -> wiki; el resto se normaliza al backend externo."""
    v = (valor or "").strip().lower()
    if v in ("wiki", "markdown", "filesystem", "fs", "llm-wiki"):
        return "wiki"
    if v in (EXTERNAL_BACKEND, "external", ""):
        return EXTERNAL_BACKEND
    raise ValueError("KF_KNOWLEDGE_BACKEND=%r no soportado (usa %s o wiki)" % (valor, EXTERNAL_BACKEND))


def resolver_destino(backend: str = "", root: str = "") -> tuple[str, str]:
    """(backend, raiz) con la MISMA precedencia que build_store. Solo resuelve.

    Existe para que la fase PLAN valide exactamente el destino que despues usaria
    la aplicacion: una sola logica de resolucion, cero sorpresas entre fases.
    """
    nombre = normalizar_backend(
        backend or os.environ.get("KF_KNOWLEDGE_BACKEND")
        or ("wiki" if (os.environ.get("KF_DOMAIN_SINK") or "").lower() == "markdown"
            else EXTERNAL_BACKEND))
    destino = (root or os.environ.get("KF_KNOWLEDGE_STORE") or "").strip()
    if not destino:
        destino = kf_paths.wiki_dir() if nombre == "wiki" else kf_paths.external_store_dir()
    return nombre, os.path.abspath(destino)


def validar_destino(backend: str = "", root: str = "") -> tuple[str, str]:
    """Validacion de FASE PLAN (issue #5): el sumidero debe EXISTIR antes de planificar.

    Solo inspecciona: nunca escribe, nunca crea el destino. Cuando algo falta lanza
    ValueError nombrando la ruta y la variable de entorno que hay que arreglar
    (KF_KNOWLEDGE_BACKEND / KF_KNOWLEDGE_STORE / KF_EXTERNAL_STORE_DIR); si todo
    esta usable devuelve (backend, raiz).

    Motivo: sin esto el backend externo inexistente fallaba PORITEM (ERROR intercalado
    entre OK SKILL, bandera sin resolver) y la corrida salia 0: fallo parcial e invisible.
    El default del repo NO se cambia (el backend varia por instalacion): se falla
    ruido y temprano, en plan, en vez de emitir items impublicables.
    """
    try:
        nombre, destino = resolver_destino(backend, root)
    except ValueError as exc:
        ruta = (root or os.environ.get("KF_KNOWLEDGE_STORE") or "").strip() \
            or kf_paths.external_store_dir()
        raise ValueError("%s | ruta: %s | arregla KF_KNOWLEDGE_BACKEND (wiki|%s) "
                         "y/o KF_KNOWLEDGE_STORE" % (exc, ruta, EXTERNAL_BACKEND)) from exc
    if os.path.exists(destino) and not os.path.isdir(destino):
        raise ValueError("%s existe pero no es un directorio | arregla KF_KNOWLEDGE_STORE "
                         "(backend %s)" % (destino, nombre))
    if nombre == EXTERNAL_BACKEND:
        paginas = os.path.join(destino, "pages")
        if not os.path.isdir(destino):
            raise ValueError("no existe %s (raiz del store externo %s) | arregla "
                             "KF_KNOWLEDGE_STORE o KF_EXTERNAL_STORE_DIR hacia un checkout "
                             "con pages/" % (destino, nombre))
        if not os.path.isdir(paginas):
            raise ValueError("no existe %s (pages del store externo %s) | arregla "
                             "KF_KNOWLEDGE_STORE o KF_EXTERNAL_STORE_DIR hacia un checkout "
                             "con pages/" % (paginas, nombre))
    elif not os.path.isdir(destino):
        raise ValueError("no existe %s (raiz de la wiki, backend %s) | arregla "
                         "KF_KNOWLEDGE_STORE a la raiz de la wiki (o KF_WIKI_DIR, o creala "
                         "antes de correr)" % (destino, nombre))
    return nombre, destino


def build_store(backend: str = "", root: str = "", skills_dir: str = "", runner=None) -> KnowledgeStore:
    """Fabrica unica del adapter. Sin backend known, falla cerrado."""
    nombre, destino = resolver_destino(backend, root)
    if nombre == "wiki":
        return FileSystemWikiStore(destino, skills_dir)
    return RepositoryStore(destino, skills_dir, runner=runner)
