"""knowledge-factory: flag -> curate -> store, como plugin de Hermes.

Pieza que faltaba del circuito de conocimiento (metodo Harrison Chase / LangChain, adaptado a este
stack): el agente levanta la mano cuando le falta o le sobra conocimiento, y un curador nocturno lo
convierte en pagina del store de conocimiento o seccion de skill. El turno NO paga latencia: la herramienta solo
hace un append a un archivo.

Superficie que registra este plugin:
  - herramienta `flag_knowledge` (escribe banderas estructuradas en disco)

El curador vive fuera del turno (tools/curator.py + cron), porque curar
conocimiento nunca debe interrumpir al agente que trabaja. Su destino se
configura con KF_KNOWLEDGE_BACKEND/KF_KNOWLEDGE_STORE (wiki o el backend externo opcional).

Fail-open: cualquier error del plugin deja a Hermes intacto.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import sys
from typing import Any

logger = logging.getLogger(__name__)

# KF_PLUGIN_PATH se deriva del modulo (o de la env, para despliegues no estandar).
# Recipe tool y resolvedor se buscan dentro del plugin / de su raiz: cero rutas fijas.
_HERE = os.path.dirname(os.path.abspath(__file__))
KF_PLUGIN_PATH = os.path.abspath(os.environ.get("KF_PLUGIN_PATH") or _HERE)
_TOOLS_DIRS = [
    os.environ.get("KF_TOOLS_DIR") or "",
    os.path.join(KF_PLUGIN_PATH, "tools"),
    os.path.join(os.path.dirname(KF_PLUGIN_PATH), "tools"),
    os.path.join(_HERE, "tools"),
]
for _d in _TOOLS_DIRS:
    if _d and os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)
try:  # resolvedor unico de paths; si falta, fallback relativo (fail-open)
    import kf_paths as _kf
except Exception:
    _kf = None


def _recipe_tool_default() -> str:
    for d in _TOOLS_DIRS:
        if d and os.path.isfile(os.path.join(d, "recipe_tool.py")):
            return os.path.join(d, "recipe_tool.py")
    return os.path.join(KF_PLUGIN_PATH, "tools", "recipe_tool.py")  # relativo al plugin


_TOOLSET = "knowledge"
RECIPE_TOOL = os.path.abspath(
    (os.environ.get("KF_RECIPES_PATH") or os.environ.get("KF_RECETARIO_PATH") or "").strip()
    or _recipe_tool_default())
_DEFAULT_DIR = os.path.join(os.path.expanduser("~"), ".hermes", "knowledge-factory", "flags")
# `surplus` is additive (contract §3.1/§3.5): existing flags of the other four kinds keep
# working unchanged.
_KINDS = ["gap", "stale", "wrong", "missing_access", "surplus"]


def _enabled() -> bool:
    raw = os.environ.get("KF_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _flag_dir() -> str:
    """Unico resolvedor: KF_STORE_DIR > KF_FLAG_DIR > KF_FLAGS_DIR > default relativo."""
    if _kf is not None:
        return _kf.flag_dir()
    for var in ("KF_STORE_DIR", "KF_FLAG_DIR", "KF_FLAGS_DIR"):
        v = (os.environ.get(var) or "").strip()
        if v:
            return os.path.abspath(v)
    return _DEFAULT_DIR


def _max_flags() -> int:
    try:
        return max(1, int(os.environ.get("KF_MAX_FLAGS_PER_SESSION", "5")))
    except Exception:
        return 5


def _store_path() -> str:
    now = datetime.datetime.now()
    d = _flag_dir()
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, now.strftime("%Y-%m") + ".jsonl")


def _existing_open(dias: int = 30) -> list[dict]:
    """Banderas abiertas recientes, para deduplicar antes de escribir."""
    out: list[dict] = []
    d = _flag_dir()
    if not os.path.isdir(d):
        return out
    corte = datetime.datetime.now() - datetime.timedelta(days=dias)
    for name in sorted(os.listdir(d)):
        if not name.endswith(".jsonl"):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    if rec.get("status") != "open":
                        continue
                    try:
                        if datetime.datetime.fromisoformat(rec.get("ts", "")) < corte:
                            continue
                    except Exception:
                        pass
                    out.append(rec)
        except Exception:
            continue
    return out


def _norm(txt: str) -> str:
    return " ".join((txt or "").lower().split())[:120]


def flag_knowledge(tool_args: dict | None = None, **kwargs: Any) -> dict:
    """Registra una bandera de conocimiento faltante o erroneo."""
    if not _enabled():
        return {"success": False, "error": "knowledge-factory desactivado (KF_ENABLED=0)"}
    args = dict(tool_args or {})
    deficit = str(args.get("deficit") or "").strip()
    if len(deficit) < 8:
        return {"success": False, "error": "deficit vacio o demasiado corto (min 8 caracteres)"}
    kind = str(args.get("kind") or "gap").strip().lower()
    if kind not in _KINDS:
        kind = "gap"
    tried = str(args.get("tried") or "").strip()
    suggest = str(args.get("suggest") or "").strip()

    # Deduplicacion: misma carencia ya declarada como abierta -> no duplicar, avisar.
    clave = _norm(deficit)
    abiertas = _existing_open()
    for rec in abiertas:
        if _norm(rec.get("deficit", "")) == clave:
            return {"success": True, "duplicate": True, "ts": rec.get("ts"),
                    "message": "ya existia una bandera abierta para este mismo hueco"}
    if len(abiertas) >= _max_flags():
        return {"success": True, "skipped": True,
                "message": "ya hay %d banderas abiertas; agrupar antes de agregar mas" % len(abiertas)}

    rec = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "deficit": deficit,
        "tried": tried,
        "suggest": suggest,
        "agent": str(args.get("agent") or os.environ.get("HERMES_PROFILE", "")),
        "source": str(args.get("source") or ""),
        "status": "open",
    }
    path = _store_path()
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    logger.debug("knowledge-factory: bandera registrada en %s", path)
    return {"success": True, "path": path, "ts": rec["ts"], "kind": kind,
            "open_flags": len(abiertas) + 1}



def _plan(days: int = 7) -> dict:
    abiertas = _existing_open(days)
    items, vistos = [], set()
    for rec in abiertas:
        clave = (_norm(rec.get("deficit", "")), _norm(rec.get("suggest", "")))
        if clave in vistos:
            continue
        vistos.add(clave)
        kind = rec.get("kind") or "gap"
        # kind=surplus (inventory, contract §3.5) carries a decision, not a content gap: the plan
        # lists it for review and nothing is ever published for it (no page, no skill patch).
        action = ("revisar" if kind == "surplus"
                  else "crear" if kind == "gap" else "actualizar")
        items.append({
            "flag_ts": rec.get("ts"),
            "kind": kind,
            "deficit": rec.get("deficit", ""),
            "tried": rec.get("tried", ""),
            "target": rec.get("suggest") or "SIN DESTINO - el curador elige pagina o skill",
            "action": action,
            "requiere_changelog": kind != "surplus",
            "fuente": "bandera " + str(rec.get("ts")),
        })
    return {"generado": datetime.datetime.now().isoformat(timespec="seconds"),
            "banderas_abiertas": len(abiertas), "banderas_unicas": len(items),
            "items": items,
            "criterio_cierre": "0 contradicciones tras aplicar (find_contradictions del store)"}


def knowledge_flags(tool_args: dict | None = None, **kwargs: Any) -> dict:
    """Lista las banderas abiertas (lectura, no cura)."""
    if not _enabled():
        return {"success": False, "error": "knowledge-factory desactivado (KF_ENABLED=0)"}
    days = int((tool_args or {}).get("days") or 30)
    abiertas = _existing_open(days)
    return {"success": True, "open": len(abiertas),
            "flags": [{"ts": r.get("ts"), "kind": r.get("kind"), "deficit": r.get("deficit"),
                       "suggest": r.get("suggest")} for r in abiertas[-25:]]}


def knowledge_curate_plan(tool_args: dict | None = None, **kwargs: Any) -> dict:
    """Plan de curacion: que tocar, con que fuente y con changelog obligatorio.

    Es la entrada del curador nocturno (cron). No escribe nada: curar conocimiento NUNCA ocurre
    en el turno del agente que trabaja.
    """
    if not _enabled():
        return {"success": False, "error": "knowledge-factory desactivado (KF_ENABLED=0)"}
    days = int((tool_args or {}).get("days") or 7)
    p = _plan(days)
    p["success"] = True
    return p


def _leer_todas_banderas(d: str) -> dict[str, list[str]]:
    """Lee TODOS los registros de banderas, mes por mes, SIN filtrar por status.

    La version vieja usaba _existing_open() como base de reescritura: al volcar esa
    lista al archivo de mes, TODAS las banderas ya resueltas del mes se borraban
    (perdida de datos, auditoria 29-nov). Aquí se conservan todas las líneas.
    """
    por_mes: dict[str, list[str]] = {}
    if not os.path.isdir(d):
        return por_mes
    for name in sorted(os.listdir(d)):
        m = re.match(r"^(20\d\d-\d\d)\.jsonl$", name)
        if not m:
            continue  # el ledger y el log de inyecciones NO son banderas: no se reescriben
        path = os.path.join(d, name)
        lineas = []
        try:
            with open(path, encoding="utf-8") as fh:
                lineas = fh.read().splitlines()
        except Exception:
            continue
        por_mes[m.group(1)] = [l for l in lineas if l.strip()]
    return por_mes


def _rewrite_mes(d: str, mes: str, lineas: list[str]) -> None:
    """Reescritura ATOMICA de un solo archivo de mes (tmp + os.replace)."""
    path = os.path.join(d, mes + ".jsonl")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for l in lineas:
            fh.write(l.rstrip("\r\n") + "\n")
    os.replace(tmp, path)


def knowledge_resolve(tool_args: dict | None = None, **kwargs: Any) -> dict:
    """Marca banderas como resueltas, con el motivo y el destino aplicado.

    CONTRATO UNICO DE CIERRE (docs/CONTRATO-KF.md §3.4, el mismo que el curador y el
    CLI): status="resolved" + resolved_at + resolved_by + resolution (motivo) +
    resolution_target (destino). Conserva resolved_ts/resolved_destino como alias.
    Regresion clave (auditoria 29-nov): reescribir SOLO el mes afectado y con TODAS
    las lineas (abiertas y resueltas) leidas de disco, atomico.
    """
    if not _enabled():
        return {"success": False, "error": "knowledge-factory desactivado (KF_ENABLED=0)"}
    args = dict(tool_args or {})
    ts_list = args.get("ts") or []
    if isinstance(ts_list, str):
        ts_list = [ts_list]
    ts_set = {str(t) for t in ts_list if str(t).strip()}
    if not ts_set:
        return {"success": False, "error": "indicar los ts de las banderas a resolver"}
    motivo = str(args.get("motivo") or "").strip()
    destino = str(args.get("destino") or "").strip()
    d = _flag_dir()
    por_mes = _leer_todas_banderas(d)
    ahora = datetime.datetime.now().isoformat(timespec="seconds")
    meses_cambiados: dict[str, list[str]] = {}
    n = 0
    for mes, lineas in sorted(por_mes.items()):
        nuevas, cambio = [], False
        for linea in lineas:
            try:
                rec = json.loads(linea)
            except Exception:
                nuevas.append(linea)
                continue
            if str(rec.get("ts")) in ts_set and rec.get("status") == "open":
                rec["status"] = "resolved"
                rec["resolved_at"] = ahora
                rec["resolved_by"] = str(args.get("agent") or "curator")
                rec["resolution"] = motivo or destino or "aplicado por el curador"
                rec["resolution_target"] = destino
                rec["resolved_ts"] = ahora             # alias de compatibilidad
                rec["resolved_destino"] = destino      # alias de compatibilidad
                cambio = True
                n += 1
                nuevas.append(json.dumps(rec, ensure_ascii=False))
            else:
                nuevas.append(linea)
        if cambio:
            meses_cambiados[mes] = nuevas
    if not n:
        # Sonda P2 volvia a devolver {"success": true, "resolved": 0} con un ts
        # inexistente (falso positivo). Sin nada que cerrar NO hay exito.
        return {"success": False, "resolved": 0, "requested": len(ts_set),
                "error": "ninguna bandera abierta de esos ts: %s" % ", ".join(sorted(ts_set))}
    for mes, lineas in meses_cambiados.items():
        _rewrite_mes(d, mes, lineas)
    return {"success": True, "resolved": n, "requested": len(ts_set),
            "resolution_target": destino,
            "meses_reescritos": sorted(meses_cambiados)}




def _log_injection(partes, banderas_n, kwargs):
    """Deja constancia de la inyeccion del turno (equivalente al registro de razonamiento de un stack con sandbox).

    Sin este registro, la inyeccion es invisible: se sabe que el hook corre, no que decidio ni
    cuanto costo. Se escribe una linea JSON por turno junto a las banderas.
    """
    import datetime
    try:
        base = _flag_dir()
        os.makedirs(base, exist_ok=True)
        linea = {
            "ts": datetime.datetime.now().isoformat(timespec="seconds"),
            "regla_dura": True,
            "banderas_abiertas": banderas_n,
            "bytes": sum(len(p) for p in partes),
            "session": str(kwargs.get("session_id") or "")[:12],
            "platform": kwargs.get("platform") or "",
            "primer_turno": bool(kwargs.get("is_first_turn")),
            "model": str(kwargs.get("model") or "")[:40],
            "motivo": _rule_motivo(),
        }
        ruta = os.path.join(base, "inyecciones-%s.jsonl" % linea["ts"][:7])
        with open(ruta, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(linea, ensure_ascii=False) + "\n")
    except Exception:
        pass  # el registro nunca puede romper el turno


def _receta_para(user_message: str) -> str:
    """Dispara la receta que corresponde al turno, sin LLM.

    Llama al portero/ejecutor en modo --match. Costo: un subproceso corto en el PRIMER turno de la
    sesion (donde ya se paga la inyeccion). Si no hay match o falla, devuelve cadena vacia: el
    disparo nunca puede romper el turno.
    """
    import subprocess as _sp
    if not (user_message or "").strip():
        return ""
    try:
        p = _sp.run([sys.executable, RECIPE_TOOL, "--match", user_message[:400], "--json"],
                    capture_output=True, text=True, errors="replace", timeout=20)
        import json as _json
        d = _json.loads(p.stdout or "{}")
    except Exception:
        return ""
    if not d.get("receta"):
        return ""
    return ("[knowledge-factory] Recipe available for this turn: '%s' (%d steps) for %s. "
            "Run it with: python %s %s --run"
            % (d["receta"], d.get("pasos", 0), ", ".join(d.get("matches") or []),
               RECIPE_TOOL, d.get("archivo", "")))

# Configurable HARD RULE: it is the core of the hook, but NOT author-owned.
# KF_RULE_TEXT / KF_RULE_REASON / KF_PROFILES / KF_HOOK_ENABLED govern it all.
DEFAULT_RULE_TEXT = (
    "HARD RULE WARNING (mandatory, not discretionary):\n"
    "Do not end the turn with a question about your own work\n"
    "(\"should I apply?\" \"should I continue?\" \"route 1, 2 or 3?\" \"restart?\").\n"
    "Long or multi-step work (>10 min) goes to delegate_task in the background\n"
    "without asking permission. Finish with: result + evidence + next step\n"
    "already running. Ask only about platform, irreversible deletion, credentials,\n"
    "commercial/business scope, or a name to be coined.\n"
    "(original in Spanish)"
)
DEFAULT_RULE_REASON = "tenant default"
DEFAULT_PROFILES = "default"
HARD_RULE = DEFAULT_RULE_TEXT  # compatibility alias (default value)


def _env_texto(nombre: str, default: str) -> str:
    """Environment text; literal \\n becomes a real newline."""
    raw = os.environ.get(nombre)
    if raw is None or not raw.strip():
        return default
    return raw.replace("\\n", "\n")


def _rule_text() -> str:
    return _env_texto("KF_RULE_TEXT", DEFAULT_RULE_TEXT)


def _rule_motivo() -> str:
    """Reason for the injection log. KF_RULE_REASON is canonical;
    KF_RULE_MOTIVO is a silent legacy alias."""
    raw = _env_texto("KF_RULE_REASON", "")
    if not raw:
        raw = _env_texto("KF_RULE_MOTIVO", DEFAULT_RULE_REASON)
    return raw.replace("\n", " ")[:200]


def _hook_enabled() -> bool:
    raw = os.environ.get("KF_HOOK_ENABLED", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _profiles() -> list[str]:
    raw = os.environ.get("KF_PROFILES")
    if raw is None or not raw.strip():
        return ["default"]
    return [p.strip().lower() for p in re.split(r"[,\s]+", raw.strip()) if p.strip()] or ["default"]


def _current_profile(kwargs: dict | None = None) -> str:
    for clave in ("profile", "agent_profile"):
        v = (kwargs or {}).get(clave)
        if v:
            return str(v).strip().lower()
    for var in ("HERMES_PROFILE", "HERMES_AGENT_PROFILE", "HERMES_PROFILE_NAME"):
        v = os.environ.get(var)
        if v and v.strip():
            return v.strip().lower()
    return "default"


def _profile_allowed(kwargs: dict | None = None) -> bool:
    """KF_PROFILES replaces hardcoded profile-lane detection."""
    perfiles = _profiles()
    return "*" in perfiles or _current_profile(kwargs) in perfiles


def _coo_lane(**kwargs: Any) -> bool:
    """Historical alias: now a configurable profile list."""
    return _profile_allowed(kwargs)


def _on_pre_llm(is_first_turn: bool = False, **kwargs: Any):
    """Single turn injector: configurable hard rule + factory state.

    One owner of the context: multiple injectors compete and pay three times
    in tokens. Everything is composed here, in fixed order, and can be turned off.
    """
    if not _hook_enabled() or not _profile_allowed(kwargs):
        return None
    partes = [_rule_text()]
    abiertas = []
    if _enabled():
        try:
            abiertas = _existing_open(30)
        except Exception:
            abiertas = []
        nudge = ("[knowledge-factory] Si al buscar conocimiento (el store configurado, skills, "
                 "repos) no encontras el dato, o lo encontras equivocado o vencido, usa "
                 "flag_knowledge ANTES de improvisar.")
        if abiertas:
            muestra = "; ".join((r.get("deficit") or "")[:60] for r in abiertas[:3])
            nudge += " Banderas abiertas: %d (ej: %s)." % (len(abiertas), muestra)
        partes.append(nudge)
    if is_first_turn:
        receta = _receta_para(str(kwargs.get("user_message") or ""))
        if receta:
            partes.append(receta)
    _log_injection(partes, len(abiertas) if _enabled() else 0, kwargs)
    return {"context": "\n\n".join(partes)}

_SCHEMA_FLAGS = {"name": "knowledge_flags",
                 "description": "Lista las banderas de conocimiento abiertas (no cura, solo lee).",
                 "parameters": {"type": "object",
                                "properties": {"days": {"type": "integer", "description": "Ventana en dias (default 30)."}}}}

_SCHEMA_PLAN = {"name": "knowledge_curate_plan",
                "description": ("Plan de curacion de las banderas abiertas: destino sugerido, accion "
                                "y fuente de cada item. Entrada del curador nocturno; no escribe nada."),
                "parameters": {"type": "object",
                               "properties": {"days": {"type": "integer", "description": "Ventana en dias (default 7)."}}}}

_SCHEMA_RESOLVE = {"name": "knowledge_resolve",
                   "description": ("Marca banderas como resueltas, con motivo y destino aplicado. "
                                   "Uso exclusivo del curador."),
                   "parameters": {"type": "object",
                                  "properties": {
                                      "ts": {"type": "array", "items": {"type": "string"},
                                             "description": "Timestamps de las banderas a resolver."},
                                      "motivo": {"type": "string", "description": "Que se hizo."},
                                      "destino": {"type": "string",
                                                  "description": "Pagina del store o skill donde quedo el conocimiento."},
                                      "agent": {"type": "string", "description": "Quien cura."}},
                                  "required": ["ts"]}}

_SCHEMA = {
    "name": "flag_knowledge",
    "description": (
        "Levanta una bandera cuando buscaste conocimiento y no lo encontraste, o el dato estaba "
        "equivocado o vencido. Un curador nocturno convierte la bandera en pagina de conocimiento "
        "o seccion de skill. Usar UNA bandera por hueco, con el destino sugerido."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "deficit": {"type": "string",
                        "description": "Que faltaba o estaba mal, en una frase (min 8 caracteres)."},
            "kind": {"type": "string", "enum": _KINDS,
                     "description": "gap = did not exist; stale = outdated; wrong = incorrect; "
                                    "missing_access = no access; surplus = exists but should "
                                    "stop occupying the index."},
            "tried": {"type": "string",
                      "description": "Que se consulto antes de rendirse (busqueda en el store X, skill Y, repo Z)."},
            "suggest": {"type": "string",
                        "description": "Donde deberia vivir el conocimiento: pagina o skill concreta."},
            "source": {"type": "string", "description": "URL o ruta de la fuente, si hubo una."},
            "agent": {"type": "string", "description": "Nombre del agente que levanta la bandera."},
        },
        "required": ["deficit"],
    },
}


def _as_text(fn):
    """Las tools de Hermes esperan un tipo soportado; un dict se rechaza.

    Se envuelve el handler en el registro, no en cada return."""
    def _h(*a, **k):
        res = fn(*a, **k)
        return res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
    _h.__name__ = getattr(fn, "__name__", "tool")
    return _h

def register(ctx: Any) -> None:
    """Entrada del loader de Hermes."""
    try:
        ctx.register_tool(
            "flag_knowledge",
            toolset=_TOOLSET,
            schema=_SCHEMA,
            handler=_as_text(flag_knowledge),
            description="Levanta una bandera de conocimiento faltante o erroneo.",
            emoji="🚩",
        )
        for nm, sch, fn, em in (
            ("knowledge_flags", _SCHEMA_FLAGS, knowledge_flags, "📋"),
            ("knowledge_curate_plan", _SCHEMA_PLAN, knowledge_curate_plan, "🧭"),
            ("knowledge_resolve", _SCHEMA_RESOLVE, knowledge_resolve, "✅"),
        ):
            ctx.register_tool(nm, toolset=_TOOLSET, schema=sch, handler=_as_text(fn), emoji=em)
        ctx.register_hook("pre_llm_call", _on_pre_llm)
        logger.debug("knowledge-factory: herramienta flag_knowledge registrada")
    except Exception:
        logger.warning("knowledge-factory: no se pudo registrar flag_knowledge", exc_info=True)
