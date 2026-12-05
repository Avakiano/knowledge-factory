#!/usr/bin/env python3
"""curator.py — curador nocturno de la fabrica de conocimiento (pieza 2).

Lee las banderas abiertas y produce un PLAN de curacion. NO escribe en el store: el plan es la
entrada del agente curador, que corre de noche y deja changelog por cada edicion.

    python curator.py --plan [--days 7] [--out plan.json]
    python curator.py --mark-resolved <ts>

Reglas del metodo: el curador nunca corre en el turno del agente que trabaja, cada edicion lleva su
fuente, y el resultado se audita con la deteccion de contradicciones del store.

FASE PLAN (issue #5): antes de emitir UN SOLO item, la corrida valida el sumidero
configurado (validar_sumidero). Si el backend o la ruta no existen, el error -con la
ruta y las variables KF_KNOWLEDGE_BACKEND/KF_KNOWLEDGE_STORE- es la PRIMERA linea de
salida y la corrida sale NON-ZERO (EXIT_SUMIDERO_INVALIDO), sin items impublicables y
sin banderas tocadas. El default del repo no se cambia: el backend varia por instalacion.
"""
import glob
import re
import argparse, datetime, json, os, sys

_AQUI = os.path.dirname(os.path.abspath(__file__))
if _AQUI not in sys.path:
    sys.path.insert(0, _AQUI)
import flag_knowledge as fk
import kf_paths  # resolvedor unico de paths
import kf_store  # adapter del destino del conocimiento (wiki | backend externo)

# Codigo de salida de la fase plan cuando el sumidero configurado no existe (issue #5).
EXIT_SUMIDERO_INVALIDO = 2


def _leer(ruta):
    """Lee un archivo cerrándolo: el open(...).read() deja ResourceWarning y handles."""
    with open(ruta, encoding="utf-8", errors="replace") as fh:
        return fh.read()

def _nombre_skill(destino: str) -> str:
    """Nombre de carpeta de un suggest 'skill:<nombre> ...', normalizado.

    El productor (skills_audit) escribe 'skill:<nombre> — consolidar ...': solo el
    primer token antes del guion/espacio es el nombre real de la skill.
    """
    texto = (destino or "").strip()
    if not texto.lower().startswith("skill:"):
        return ""
    crudo = texto.split(":", 1)[1].strip().lower()
    return re.split(r"[\s,;]|–|—|\.", crudo, maxsplit=1)[0].rstrip("-_")


def _es_bucle_skill(deficit: str, suggest: str) -> bool:
    """True si una bandera de DUPLICADOS pide arreglar dentro de la skill denunciada.

    Es el bucle KF-07: skills_audit detecta 'The skill <nombre> has N duplicated
    lessons' y sugiere 'skill:<nombre> — consolidate ...'. Escribir esa leccion
    en <nombre> anade otro duplicado: el auditor vuelve a levantar la bandera y
    el archivo crece cada noche. La accion correcta es 'revisar' (un humano
    consolida), igual que surplus.

    NO cubre banderas stale genericas hacia una skill: esas si deben parchearse
    (KF-04). Exigir ademas evidencia de duplicados en el deficit evita matar el
    ruteo legitimate.
    """
    nombre = _nombre_skill(suggest)
    if not nombre:
        return False
    texto = (deficit or "").lower()
    duplicados = ("duplicat" in texto or "repeated" in texto or
                  "repetid" in texto or "duplicad" in texto)
    if not duplicados:
        return False
    # Coincidencia como token: evita falsos positivos por substring ('skill-a'
    # dentro de 'skill-ab'). El deficit del auditor dice "The skill <nombre> ...".
    tokens = set(re.findall(r"[a-z0-9][a-z0-9_-]*", texto))
    return nombre in tokens


def build_plan(days=7):
    banderas = [b for b in fk.load(days) if b.get("status") == "open"]
    items, vistos = [], set()
    for b in banderas:
        clave = (b.get("deficit", "").strip().lower(), b.get("suggest", "").strip().lower())
        if clave in vistos:
            continue
        vistos.add(clave)
        kind = b.get("kind") or "gap"
        target = b.get("suggest", "") or "SIN DESTINO - el curador elige pagina o skill"
        # Ruteo determinista: el productor puede pedir skill EXPLICITO con "skill: <nombre>",
        # o una bandera stale (consolidar lecciones en una skill existente) tambien va a skill.
        # Antes action=='skill' nunca se emitia (codigo muerto) y todo 'stale' se converting en
        # pagina: el bucle de duplicados no cerraba nunca.
        # kind=surplus (inventory, contract §3.5) carries a decision, not a content gap: the
        # auditor only detects, so the item is listed for review and nothing is published for it.
        if _es_bucle_skill(b.get("deficit", ""), b.get("suggest", "")):
            # KF-07: la bandera denuncia duplicados en la MISMA skill a la que
            # quiere parchear. Escribir aqui cerraria el bucle: cada leccion es
            # otro duplicado. Un humano consolida; apply_plan lo deja open.
            action = "revisar"
        elif kind == "surplus":
            action = "revisar"
        else:
            action = "skill" if (target.strip().lower().startswith("skill:")
                                 or kind in ("stale", "procedural")) else (
                "crear" if kind == "gap" else "actualizar")
        items.append({
            "flag_ts": b.get("ts"),
            "kind": kind,
            "deficit": b.get("deficit", ""),
            "tried": b.get("tried", ""),
            "target": target,
            "action": action,
            "requiere_changelog": kind != "surplus" and action != "revisar",
            "fuente": "bandera " + str(b.get("ts")),
        })
    return {
        "generado": datetime.datetime.now().isoformat(timespec="seconds"),
        "banderas_abiertas": len(banderas),
        "banderas_unicas": len(items),
        "items": items,
        "criterio_cierre": "0 contradicciones tras aplicar (find_contradictions del store)",
    }


def marcar_resuelta(ts, destino="", by="curator", motivo=""):
    """Cierra la bandera aplicada. Implementacion UNICA de cierre (contrato §3.4).

    CONTRATO UNICO DE CIERRE (una sola forma, los tres escritores la usan):
      status="resolved", resolved_at (ISO local), resolved_by, resolution (motivo),
      resolution_target (destino: "skill: <carpeta>" | "pagina: <archivo>").
    Antes tenia tres esquemas sin interseccion (resolved_ts/resolved_destino en el curador,
    resolved_at/resolution_target en la tool, solo resolved_ts en el CLI). Se escriben los
    nombres CANONICOS y se conservan resolved_ts/resolved_destino como alias para lectores
    viejos. Reemplazo atomico y solo archivos de banderas: el ledger y el log de inyecciones
    viven en la misma carpeta y no tienen "status", asi que no se tocan.
    """
    tocadas = 0
    if not os.path.isdir(fk.STORE):
        return 0
    ahora = datetime.datetime.now().isoformat(timespec="seconds")
    for ruta in sorted(glob.glob(os.path.join(fk.STORE, "*.jsonl"))):
        if not fk._es_bandera(os.path.basename(ruta)):
            continue
        filas, cambios = [], False
        for linea in _leer(ruta).splitlines():
            if not linea.strip():
                continue
            try:
                d = json.loads(linea)
            except Exception:
                filas.append(linea); continue
            if d.get("ts") == ts and d.get("status") == "open":
                d["status"] = "resolved"
                d["resolved_at"] = ahora
                d["resolved_by"] = by
                d["resolution"] = motivo or destino or "aplicado por el curador"
                d["resolution_target"] = destino
                # alias de compatibilidad para lectores viejos
                d["resolved_ts"] = ahora
                d["resolved_destino"] = destino
                cambios = True
                tocadas += 1
            filas.append(json.dumps(d, ensure_ascii=False))
        if cambios:
            tmp = ruta + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(chr(10).join(filas) + chr(10))
            os.replace(tmp, ruta)
    return tocadas


def mark_resolved(ts):
    """Compatibilidad con --mark-resolved: delega en la implementacion unica."""
    return marcar_resuelta(ts)




# __getattr__ (PEP 562) NO sirve para globales internos: LOAD_GLOBAL no consulta
# el __getattr__ del modulo y un global ausente lanza NameError (NameError real por
# esto en los probes de test_paths_config). Patron correcto:
#   - el valor se CONGELA al import (para lectores externos y para LOAD_GLOBAL)
#   - el codigo interno NUNCA lee el global directo: usa _ruta(nombre), que
#     devuelve kf_paths CALIENTE si el global sigue siendo el de import (env
#     vigente), y respeta el valor si ALGUIEN lo reasigno (fk.STORE en tests).
_SKILLS_DIR_IMPORT = kf_paths.skills_dir()
_LEDGER_IMPORT = kf_paths.ledger_path()
_EXTERNAL_STORE_IMPORT = kf_paths.external_store_dir()
SKILLS_DIR = _SKILLS_DIR_IMPORT
LEDGER = _LEDGER_IMPORT
EXTERNAL_STORE = _EXTERNAL_STORE_IMPORT
_Getter = {"SKILLS_DIR": kf_paths.skills_dir, "LEDGER": kf_paths.ledger_path,
           "EXTERNAL_STORE": kf_paths.external_store_dir}


def _ruta(nombre: str) -> str:
    """Ruta calibrada (hot) o reasignada por test — ver comentario del bloque."""
    _DE_IMPORT_SN = {"SKILLS_DIR": _SKILLS_DIR_IMPORT, "LEDGER": _LEDGER_IMPORT,
                     "EXTERNAL_STORE": _EXTERNAL_STORE_IMPORT}
    actual = globals().get(nombre)
    if actual and actual != _DE_IMPORT_SN[nombre]:
        return actual          # reasignado externamente (test/proceso): respetar
    return _Getter[nombre]()   # caliente: env vigente en este instante


def _hash(ruta):
    import hashlib as _h
    try:
        with open(ruta, "rb") as fh:
            return _h.sha256(fh.read()).hexdigest()[:16]
    except Exception:
        return ""


def _ledger(accion, ruta, antes, despues, fuente=""):
    """Registro append-only de cada mutacion, igual que el curador nativo de Hermes.

    Con el hash de antes y despues se puede revertir a mano; sin esto, una mutacion equivocada
    no deja rastro de como estaba el archivo.
    """
    import datetime as _dt
    try:
        LEDGER_USO = _ruta("LEDGER")
        os.makedirs(os.path.dirname(LEDGER_USO), exist_ok=True)
        with open(LEDGER_USO, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "ts": _dt.datetime.now().isoformat(timespec="seconds"),
                "accion": accion, "archivo": str(ruta),
                "hash_antes": antes, "hash_despues": despues, "fuente": fuente,
            }, ensure_ascii=False) + chr(10))
    except Exception:
        pass

def _find_skill(texto: str):
    """Busca una skill EXISTENTE cuyo nombre/titulo matchee con el texto de la bandera.

    Regla anti-sprawl: el curador NUNCA crea una skill nueva por su cuenta. Si el conocimiento es
    procedimental y hay una skill que le corresponde, la parchea; si no hay ninguna, deja la bandera
    como candidata y escribe la pagina en el store externo para que un humano decida.
    """
    import re as _re
    stop = {"el", "la", "lo", "de", "del", "que", "en", "y", "a", "con", "para", "por", "se", "no",
            "un", "una", "los", "las", "al", "es", "como", "mas", "sin", "sobre", "tra"}
    tokens = [w for w in _re.findall(r"[a-z0-9]{4,}", (texto or "").lower()) if w not in stop]
    if not tokens:
        return None
    mejor, mejor_puntaje = None, 0
    for ruta in glob.glob(os.path.join(_ruta("SKILLS_DIR"), "**", "SKILL.md"), recursive=True):
        nombre = os.path.basename(os.path.dirname(ruta)).lower()
        try:
            cabeza = _leer(ruta)[:1200].lower()
        except Exception:
            continue
        en_nombre = sum(1 for tk in tokens if tk in nombre)
        if en_nombre == 0:
            continue  # el cuerpo por si solo no basta: parchearia skills sin relacion
        puntaje = en_nombre * 3 + sum(1 for tk in tokens if tk in cabeza)
        if puntaje > mejor_puntaje:
            mejor, mejor_puntaje = ruta, puntaje
    return (mejor, mejor_puntaje) if mejor_puntaje >= 6 else None


def _bloque_leccion(item: dict, fuente: str) -> str:
    """Bloque markdown de una leccion curada (lo que el adapter persiste)."""
    marca = "<!-- kf:%s -->" % fuente
    return (
        "\n## Leccion curada (%s)\n\n"
        "- **Que fallo:** %s\n"
        "- **Que se intento:** %s\n"
        "- **Como resolverlo:** %s\n%s\n"
        % (datetime.date.today().isoformat(),
           item.get("deficit", ""), item.get("tried", "") or "(no registrado)",
           item.get("target", ""), marca)
    )


def _append_skill(ruta: str, item: dict, fuente: str) -> bool:
    """Compatibilidad: anexa la leccion directamente a una SKILL.md.

    El flujo normal pasa por el adapter (kf_store), que decide el destino.
    """
    bloque = _bloque_leccion(item, fuente)
    txt = _leer(ruta)
    if bloque.strip() in txt:
        return False
    if "## Pitfalls" in txt:
        txt = txt.replace("## Pitfalls", "## Pitfalls" + bloque, 1)
    else:
        txt = txt.rstrip() + bloque
    with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(txt)
    return True

EXTERNAL_STORE = _EXTERNAL_STORE_IMPORT  # el global queda por compat; los usos internos van con _ruta()

# Destino del conocimiento: NUNCA se asume una memoria concreta. El adapter
# (kf_store) abstrae un repo externo, una wiki de archivos o cualquier backend futuro.
# KF_DOMAIN_SINK/KF_KNOWLEDGE_DIR se conservan como alias compatibles.
KF_DOMAIN_SINK = (os.environ.get("KF_DOMAIN_SINK") or kf_store.EXTERNAL_BACKEND).strip().lower()
KF_KNOWLEDGE_DIR = (os.environ.get("KF_KNOWLEDGE_DIR") or
                    os.path.join(kf_paths.home(), "knowledge"))
KF_KNOWLEDGE_BACKEND = (os.environ.get("KF_KNOWLEDGE_BACKEND") or "").strip().lower()
KF_KNOWLEDGE_STORE = (os.environ.get("KF_KNOWLEDGE_STORE") or "").strip()
_SINKS = (kf_store.EXTERNAL_BACKEND, "external", "markdown", "wiki")
_SINK_IMPORT = KF_DOMAIN_SINK
_KDIR_IMPORT = KF_KNOWLEDGE_DIR
_BACKEND_IMPORT = KF_KNOWLEDGE_BACKEND
_STORE_IMPORT = KF_KNOWLEDGE_STORE


def _sink():
    """Alias historico: (carpeta, publicar?). El codigo nuevo usa _store()."""
    if KF_DOMAIN_SINK in ("markdown", "wiki"):
        return KF_KNOWLEDGE_DIR, False
    return os.path.join(_ruta("EXTERNAL_STORE"), "pages"), True


def _store():
    """Fabrica caliente del adapter (respeta env vigente y reasignaciones de test)."""
    backend = globals().get("KF_KNOWLEDGE_BACKEND")
    destino = globals().get("KF_KNOWLEDGE_STORE")
    if backend == _BACKEND_IMPORT:
        backend = (os.environ.get("KF_KNOWLEDGE_BACKEND") or backend)
    if destino == _STORE_IMPORT:
        destino = (os.environ.get("KF_KNOWLEDGE_STORE") or destino)
    sumidero = globals().get("KF_DOMAIN_SINK")
    kdir = globals().get("KF_KNOWLEDGE_DIR")
    if sumidero != _SINK_IMPORT or kdir != _KDIR_IMPORT:
        # compatibilidad con tests y despliegues que usan los alias viejos
        if sumidero in ("markdown", "wiki"):
            backend, destino = "wiki", kdir or destino
        elif sumidero in (kf_store.EXTERNAL_BACKEND, "external"):
            backend, destino = kf_store.EXTERNAL_BACKEND, destino or _ruta("EXTERNAL_STORE")
    backend = kf_store.normalizar_backend(backend or sumidero)
    if not destino:
        # La ruta caliente del curador gana al default del resolvedor: así un
        # test (o un despliegue) puede reasignar cur.EXTERNAL_STORE sin tocar la env.
        destino = _ruta("EXTERNAL_STORE") if backend == kf_store.EXTERNAL_BACKEND else kf_paths.wiki_dir()
    return kf_store.build_store(backend, destino, skills_dir=_ruta("SKILLS_DIR"))


def tienda_raiz_fallback() -> str:
    """Ruta que SE HABRIA usado si la fabrica hubiera podido construirse (para el mensaje)."""
    try:
        nombre = kf_store.normalizar_backend(
            (globals().get("KF_KNOWLEDGE_BACKEND") or "").strip()
            or (globals().get("KF_DOMAIN_SINK") or "").strip())
    except ValueError:
        nombre = kf_store.EXTERNAL_BACKEND
    return (kf_paths.wiki_dir() if nombre == "wiki" else kf_paths.external_store_dir())


def validar_sumidero():
    """Validacion de FASE PLAN (issue #5): el sumidero debe existir ANTES del plan.

    Misma resolucion que usa la aplicacion (_store), pero aqui SOLO se inspecciona:
    nunca escribe y nunca crea el destino. Si el backend no existe o la ruta no
    existe, lanza ValueError con la ruta y las variables de entorno a arreglar
    (KF_KNOWLEDGE_BACKEND / KF_KNOWLEDGE_STORE / KF_EXTERNAL_STORE_DIR).

    El CLI la invoca ANTES de construir el plan y convierte el ValueError en un
    error claro como PRIMERA linea de salida + exit non-zero (EXIT_SUMIDERO_INVALIDO),
    sin emitir items impublicables (los 'OK SKILL' junto al 'ERROR no existe ...' del
    bug medido) ni tocar banderas. No vive en apply_plan por decision del dueno: la
    validacion es de fase plan; apply_plan conserva su fail-closed por item.
    El default del repo NO se reemplaza por otro backend: varia por instalacion, aqui
    solo se falla ruido y temprano cuando el destino falta.
    """
    if KF_DOMAIN_SINK not in _SINKS:
        raise ValueError("KF_DOMAIN_SINK=%r no soportado (usa markdown, wiki, external o %s) "
                         "| arregla KF_DOMAIN_SINK / KF_KNOWLEDGE_BACKEND"
                         % (KF_DOMAIN_SINK, kf_store.EXTERNAL_BACKEND))
    try:
        tienda = _store()
    except ValueError as exc:
        ruta = (globals().get("KF_KNOWLEDGE_STORE") or "").strip() or tienda_raiz_fallback()
        raise ValueError("%s | ruta: %s | arregla KF_KNOWLEDGE_BACKEND (wiki|%s) "
                         "y/o KF_KNOWLEDGE_STORE"
                         % (exc, ruta, kf_store.EXTERNAL_BACKEND)) from exc
    kf_store.validar_destino(tienda.name, tienda.root)
    return tienda


def _slug(txt: str, ts: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", (txt or "").lower()).strip("-")[:60]
    # Full YYYYMMDDTHHMMSS date: a time-only suffix would make flags from different
    # days collide in the same file (double frontmatter). Extract the date from the
    # timestamp instead of truncating a suffix:
    # un ts sin fecha valida cae al reloj y no puede colisionar con otro dia.
    return (s or "bandera") + "-" + _marca_slug(ts)


def _marca_slug(ts) -> str:
    """YYYYMMDDTHHMMSS a partir de un ts ISO/compacto; si no trae fecha completa,
    uses datetime.now(). Never returns a time-only suffix (avoids day collisions)."""
    texto = str(ts or "")
    m = re.match(r"^\s*(\d{4})-?(\d{2})-?(\d{2})[T\s](\d{2}):?(\d{2}):?(\d{2})", texto)
    if not m:
        m = re.match(r"^\s*(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", texto)
    if m:
        anio, mes, dia, hora, minuto, segundo = m.groups()
        return "%s%s%sT%s%s%s" % (anio, mes, dia, hora, minuto, segundo)
    return datetime.datetime.now().strftime("%Y%m%dT%H%M%S")



# Alias historico: apply_plan llamaba a _marcar_resuelta. Una sola implementacion.
_marcar_resuelta = marcar_resuelta

def apply_plan(items, dry_run=False):
    """Publica cada item en el store configurado y cierra la bandera si salio bien.

    El destino NO es hardcoded: se resuelve con el adapter kf_store
    (KF_KNOWLEDGE_BACKEND=wiki|<externo>, KF_KNOWLEDGE_STORE=ruta). Las paginas
    existentes nunca se reescriben: solo se anexa la referencia de la bandera.
    """
    hechas = []
    if KF_DOMAIN_SINK not in _SINKS:
        return [{"error": "KF_DOMAIN_SINK=%r no soportado (usa markdown o el backend externo)" % KF_DOMAIN_SINK}]
    try:
        tienda = _store()
    except ValueError as exc:
        return [{"error": str(exc)}]
    for it in items:
        ts = str(it.get("flag_ts") or "")
        destino_txt = str(it.get("target") or "")
        # KF-07: defensa en profundidad. Un plan viejo o un item armado a mano
        # con action='skill' tampoco debe escribir dentro de la skill denunciada:
        # esa leccion seria un duplicado mas y el auditor levantaria otra bandera.
        if _es_bucle_skill(str(it.get("deficit") or ""), destino_txt):
            hechas.append({"skipped": True, "flag_ts": ts,
                           "reason": "duplicado auto-referenciado: revision humana, sin escritura"})
            continue
        # Contract §3.5: a surplus flag carries a decision (keep or archive), never a page and
        # never a skill patch. The item is skipped and the flag STAYS OPEN until the curator or a
        # human decides: closing here would claim a publish that never happened (§3.4 rule 2).
        if str(it.get("kind") or "") == "surplus" or it.get("action") == "revisar":
            hechas.append({"skipped": True, "flag_ts": ts,
                           "reason": "surplus: needs a human or curator decision"})
            continue
        destino_explicito = destino_txt.strip().lower().startswith("skill:")
        # Ruteo (KF-04): banderas con suggest: skill:<nombre> y/o kind=stale se despachan
        # por _find_skill, destino final skill:<nombre>. Gap NUNCA va a skill (contrato
        # KF-04 §3). Entra si: action=='skill' (emitido por build_plan para stale/kind),
        # target dice "skill: <nombre>" explicito, o kind procedural/stale.
        quiere_skill = destino_explicito or it.get("action") == "skill" or it.get("kind") in ("stale", "procedural")
        if quiere_skill:
            hit = None
            puntaje = 0
            if destino_explicito:
                # "skill: <nombre> [— texto explicativo]" -> solo el nombre de carpeta.
                nombre = _nombre_skill(destino_txt)
                for c in glob.glob(os.path.join(_ruta("SKILLS_DIR"), nombre, "SKILL.md")) + \
                         glob.glob(os.path.join(_ruta("SKILLS_DIR"), "**", nombre, "SKILL.md"), recursive=True):
                    hit = c
                    break
            if not hit:
                h = _find_skill("%s %s" % (it.get("deficit", ""), destino_txt))
                if h:
                    hit, puntaje = h
            if hit:
                ruta_skill = hit[0] if isinstance(hit, tuple) else hit
                if dry_run:
                    hechas.append({"would_patch_skill": ruta_skill, "puntaje": puntaje or "placeholder"})
                    continue
                antes = _hash(ruta_skill)
                nombre_skill = os.path.basename(os.path.dirname(ruta_skill))
                try:
                    escrito = tienda.update_skill(nombre_skill, _bloque_leccion(it, ts or "sin-fuente"),
                                                  source=ts or "sin-fuente")
                    if escrito.get("error"):
                        raise IOError(escrito["error"])
                    cambiada = bool(escrito.get("escrito"))
                    _ledger("patch_skill", escrito.get("skill", ruta_skill), antes,
                            _hash(escrito.get("skill", ruta_skill)), ts or "")
                    cierre_ok = bool(escrito.get("publicado"))
                    error = "" if cierre_ok else "el adapter no publico la skill"
                except Exception as e:
                    cambiada, cierre_ok, error = False, False, "escritura de SKILL.md fallo: %r" % (e,)
                # CONTRATO: solo se cierra la bandera si la escritura salio bien
                # (en la ruta skill no hay commit/sync que verificar).
                if cierre_ok:
                    _marcar_resuelta(ts, "skill: %s" % nombre_skill)
                hechas.append({"skill": escrito.get("skill", ruta_skill) if cierre_ok else ruta_skill,
                               "puntaje": puntaje, "escrito": cambiada,
                               "synced": "n/a", "resuelta": cierre_ok,
                               **({"cierre": "NO resuelta: %s" % error} if error else {})})
                continue
        slug = _slug(it.get("target") or it.get("deficit"), ts)
        titulo = (it.get("deficit") or "Conocimiento faltante")[:90]
        cuerpo = (
            "# %s\n\n"
            "**Que faltaba:** %s\n\n"
            "**Que se intento:** %s\n\n"
            "**Donde deberia vivir:** %s\n\n"
            "*Curado automaticamente por knowledge-factory desde una bandera del agente.*\n"
            % (titulo, it.get("deficit", ""), it.get("tried", "") or "(no registrado)",
               it.get("target", ""))
        )
        categoria = "ops" if it.get("kind") in ("stale", "procedural") else "concepts"
        if dry_run:
            # Fail cerrado como la escritura real: si el backend externo no tiene
            # pages/, informar el error en vez de prometer una ruta inexistente.
            paginas = getattr(tienda, "pages_dir", "")
            if paginas and not os.path.isdir(paginas):
                hechas.append({"error": "no existe %s" % paginas, "publicado": False})
                continue
            destino = (tienda.path_for(slug, categoria) if hasattr(tienda, "path_for")
                       else os.path.join(tienda.root, slug + ".md"))
            hechas.append({"would_write": destino, "bytes": len(cuerpo)})
            continue
        res = tienda.save_page(slug, cuerpo, category=categoria, source=ts, title=titulo)
        if res.get("error"):
            hechas.append(res)
            continue
        path = res.get("page") or ""
        antes_pagina = _hash(path)
        _ledger("write_page", path, antes_pagina, _hash(path), ts or "")
        # CONTRATO: la bandera SOLO se cierra si el adapter reporta publicacion.
        # En el backend externo eso exige commit y sync correctos; en wiki, archivo escrito.
        publicacion_ok = bool(res.get("publicado"))
        if publicacion_ok:
            _marcar_resuelta(ts, "pagina: %s" % os.path.basename(path))
        hechas.append({"page": path, "nuevo": res.get("nuevo"), "sink": res.get("sink", KF_DOMAIN_SINK),
                       "commit": res.get("commit"), "sync_rc": res.get("sync_rc"),
                       "resuelta": publicacion_ok,
                       **({} if publicacion_ok else
                          {"cierre": "NO resuelta: commit=%s sync_rc=%s"
                           % (res.get("commit"), res.get("sync_rc"))})})
    return hechas

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out", default="")
    ap.add_argument("--mark-resolved", default="")
    ap.add_argument("--apply", action="store_true", help="crea las paginas en el store externo y sincroniza")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.mark_resolved:
        n = mark_resolved(a.mark_resolved)
        print("banderas marcadas resueltas:", n)
        return
    # FASE PLAN (issue #5): el sumidero se valida ANTES de construir el plan, asi que
    # el error es la PRIMERA linea de salida y la corrida sale NON-ZERO. Antes el
    # backend faltante fallaba por item ('ERROR no existe ...' intercalado entre
    # 'OK SKILL') y el proceso aun asi salia 0: fallo parcial e invisible en el cron.
    try:
        validar_sumidero()
    except ValueError as exc:
        print("ERROR sumidero de conocimiento invalido: %s" % exc)
        print("Plan detenido en fase plan: 0 items emitidos, 0 banderas tocadas. "
              "Configura KF_KNOWLEDGE_BACKEND / KF_KNOWLEDGE_STORE y vuelve a correr.")
        return EXIT_SUMIDERO_INVALIDO
    if a.apply:
        p = build_plan(a.days)
        if not p["items"]:
            print("nada que curar: 0 banderas abiertas")
            return
        res = apply_plan(p["items"], dry_run=a.dry_run)
        for r in res:
            if r.get("error"):
                print("ERROR", r["error"]); continue
            if r.get("skipped"):
                # inventory flag: skipped on purpose, nothing was published
                print("SKIP", "surplus", "| reason=", r.get("reason"), "| flag_ts=", r.get("flag_ts"))
                continue
            if r.get("skill"):
                print(("DRY " if a.dry_run else "OK  "), "SKILL", os.path.basename(os.path.dirname(r["skill"])),
                      "| escrito=", r.get("escrito"))
            elif r.get("would_patch_skill"):
                print("DRY  SKILL", os.path.basename(os.path.dirname(r["would_patch_skill"])),
                      "| puntaje=", r.get("puntaje"))
            else:
                print(("DRY " if a.dry_run else "OK  "), "PAGINA", os.path.basename(str(r.get("page") or r.get("would_write") or "")),
                      "| nuevo=", r.get("nuevo"), "| commit=", r.get("commit"), "| sync_rc=", r.get("sync_rc"))
        return
    p = build_plan(a.days)
    txt = json.dumps(p, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(txt)
        print("plan escrito:", a.out, "| items:", len(p["items"]))
    else:
        print(txt)


if __name__ == "__main__":
    sys.exit(main())
