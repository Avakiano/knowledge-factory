#!/usr/bin/env python3
"""flag_knowledge.py — el agente "levanta la mano" cuando le falta conocimiento.

Pieza 1 de la fabrica de conocimiento (metodo Harrison Chase / LangChain): el trabajo del dia
tiene que corregir el conocimiento de manana. Una bandera NO es un bug: es un hueco o un error
detectado en el conocimiento mientras se trabaja.

    python flag_knowledge.py --deficit "Falta como consultar el saldo de una cuenta HTS" \
        --tried "store search, skill hedera-token-payment-verification" \
        --suggest "pagina en dominio/hedera sobre saldo HTS" --agent default

    python flag_knowledge.py --list [--days 14] [--json]
"""
import argparse, datetime, glob, json, os, re

import kf_paths  # resolvedor unico de paths
# El nombre documentado en plugin.yaml es KF_FLAG_DIR (singular); KF_FLAGS_DIR (variante) es alias
# aceptado. Resolucion unica en kf_paths.flag_dir(): KF_FLAG_DIR > KF_FLAGS_DIR > default.
# __getattr__ (PEP 562) NO sirve para la resolucion de globales INTERNOS: un `STORE`
# referido dentro de las funciones del propio modulo lanza NameError si el global no
# existe (fallo real medido con los probes de test_paths_config). Patron corregido:
#   - STORE se congela al import (compat: lectores externos y reasignacion de tests),
#   - el codigo interno usa _store(), que respeta la reasignacion externa (fk.STORE = tmp)
#     y en caso contrario lee kf_paths CALIENTE (env vigente). Queda cerrado el
#     split-brain de la auditoria 29-nov: escribir y leer pasan por la misma funcion.
_STORE_IMPORT = kf_paths.flag_dir()
STORE = _STORE_IMPORT


def _store() -> str:
    actual = globals().get("STORE")
    if actual and actual != _STORE_IMPORT:
        return actual
    return kf_paths.flag_dir()

_RE_MES = re.compile(r"^20\d\d-\d\d\.jsonl$")


def _es_bandera(name):
    """Solo los archivos de banderas (AAAAMM.jsonl).

    En STORE conviven _curator_ledger.jsonl (registro de mutaciones) e inyecciones-*.jsonl
    (log de inyecciones). Ninguno tiene "status": load() los contaba como banderas y --resolve
    podia reescribirlos, vaciandolos.
    """
    return bool(_RE_MES.match(name))


def _leer(ruta):
    """Lee un archivo cerrándolo: el open(...).read() deja ResourceWarning y handles."""
    with open(ruta, encoding="utf-8", errors="replace") as fh:
        return fh.read()

def _path(dt=None):
    dt = dt or datetime.datetime.now()
    store = _store()
    os.makedirs(store, exist_ok=True)
    return os.path.join(store, dt.strftime("%Y-%m.jsonl"))


def add(deficit, tried="", suggest="", agent="", source="", kind="gap"):
    if not deficit or len(deficit.strip()) < 8:
        raise SystemExit("la bandera necesita un deficit descriptivo (min 8 chars)")
    rec = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "kind": kind,                      # gap | stale | wrong | missing_access | surplus
        "deficit": deficit.strip(),
        "tried": tried.strip(),
        "suggest": suggest.strip(),
        "agent": agent.strip() or os.environ.get("HERMES_PROFILE", ""),
        "source": source.strip(),
        "status": "open",
    }
    with open(_path(), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def load(days=30):
    out = []
    store = _store()
    if not os.path.isdir(store):
        return out
    desde = datetime.datetime.now() - datetime.timedelta(days=days)
    for name in sorted(os.listdir(store)):
        if not _es_bandera(name):
            continue
        with open(os.path.join(store, name), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                try:
                    if datetime.datetime.fromisoformat(rec["ts"]) < desde:
                        continue
                except Exception:
                    pass
                out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deficit", default="")
    ap.add_argument("--tried", default="")
    ap.add_argument("--suggest", default="")
    ap.add_argument("--agent", default="")
    ap.add_argument("--source", default="")
    # `surplus` is additive (contract §3.1/§3.5): an existing producer of gap/stale/wrong/
    # missing_access flags keeps working unchanged.
    ap.add_argument("--kind", default="gap",
                    choices=["gap", "stale", "wrong", "missing_access", "surplus"])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--resolve", default="", metavar="TEXTO",
                    help="marca resuelta la bandera cuyo contenido coincida (parcial)")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.list:
        recs = load(a.days)
        if a.json:
            print(json.dumps(recs, ensure_ascii=False, indent=1))
            return
        abiertas = [r for r in recs if r.get("status") == "open"]
        print("banderas: %d (abiertas %d) en %d dias" % (len(recs), len(abiertas), a.days))
        for r in abiertas[-15:]:
            print("  [%s] %s%s" % (r.get("ts", "")[5:16], r.get("deficit", "")[:90],
                                   ("  -> " + r.get("suggest", "")) if r.get("suggest") else ""))
        return
    if a.resolve:
        objetivo = a.resolve.lower()
        tocadas = 0
        for ruta in sorted(glob.glob(os.path.join(_store(), "*.jsonl"))):
            if not _es_bandera(os.path.basename(ruta)):
                continue  # ledger e inyecciones no son banderas: reescribirlos los vacia
            filas, cambios = [], False
            for linea in _leer(ruta).splitlines():
                if not linea.strip():
                    continue
                d = json.loads(linea)
                if d.get("status") == "open" and objetivo in json.dumps(d, ensure_ascii=False).lower():
                    ahora = datetime.datetime.now().isoformat(timespec="seconds")
                    d["status"] = "resolved"
                    # CONTRATO UNICO DE CIERRE (doc/CONTRATO-KF.md §3.4): mismos campos
                    # que el curador y la tool — resolved_at/by/resolution/resolution_target
                    d["resolved_at"] = ahora
                    d["resolved_by"] = "cli"
                    d.setdefault("resolution", "resuelta manual via flag_knowledge --resolve")
                    if not d.get("resolution_target"):
                        d["resolution_target"] = ""
                    d["resolved_ts"] = ahora          # alias de compatibilidad
                    cambios = True
                    tocadas += 1
                filas.append(json.dumps(d, ensure_ascii=False))
            if cambios:
                tmp = ruta + ".tmp"
                with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(chr(10).join(filas) + chr(10))
                os.replace(tmp, ruta)
        print("banderas resueltas: %d" % tocadas)
        return
    rec = add(a.deficit, a.tried, a.suggest, a.agent, a.source, a.kind)
    print("bandera registrada:", rec["ts"], "->", _path())


if __name__ == "__main__":
    main()
