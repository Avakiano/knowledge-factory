#!/usr/bin/env python3
"""Skill auditor for knowledge-factory — READ-ONLY over the skill tree.

Hermes already ships a writer loop (`agent/background_review.py`) that rewrites the skill library
after every turn. That loop is native and out of reach; what the method is missing is a READER:
something that inspects what is written and reports what is duplicated, contradicted, or does not
earn its place in the prompt index.

Two modes, both read-only (this tool never edits, moves or archives a SKILL.md):

    python tools/skills_audit.py                    # duplicate lessons in skills modified today
    python tools/skills_audit.py --dias 2           # same, wider window
    python tools/skills_audit.py --dias 1 --flag    # ...and raise one flag per finding

    python tools/skills_audit.py --inventario           # cross-check .usage.json vs SKILL.md files
    python tools/skills_audit.py --inventario --flag    # ...and raise kind=surplus flags
    python tools/skills_audit.py --inventario --json    # machine-readable report

Contract (docs/CONTRACT-KF.md, section 3.5 "Inventory audit"):
- detection only: archiving is a decision for the curator or a human, never for this tool;
- every path resolves through `kf_paths` (environment variable + default, no author paths);
- fail open: telemetry that is missing or corrupt is reported as unavailable and the process
  still exits 0, raising no flags (a fresh install ships no `.usage.json` yet).
"""
from __future__ import annotations

import argparse
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

import kf_paths                 # single path resolver (env var + default)
import flag_knowledge as fk     # SAME write path as the CLI: flags are never duplicated here

SKILLS = kf_paths.skills_dir()  # import-time snapshot kept for compatibility; new code calls _skills_dir()
FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flag_knowledge.py")

USAGE_FILE = ".usage.json"      # Hermes sidecar telemetry, keyed by skill (optionally path-qualified)
SKILL_FILE = "SKILL.md"         # one per skill; its folder name is the skill name
ARCHIVE_DIR = ".archive"        # where a retired skill goes; archived skills are never candidates
SUGGEST_PREFIX = "archive:"     # surplus destination; deliberately NOT the `skill:` curator route
FLAG_LOOKBACK_DAYS = 3650       # dedupe window: an open surplus flag is never raised twice
AGENT = "skills_audit"
SOURCE = "inventario"


def _skills_dir() -> str:
    """Skills root resolved at CALL time, so `KF_SKILLS_DIR` set after import is honored."""
    return kf_paths.skills_dir()


def _norm(linea: str) -> str:
    sin = re.sub(r"[^a-z0-9\u00e1\u00e9\u00ed\u00f3\u00fa\u00f1 ]", " ", linea.lower())
    return re.sub(r"\s+", " ", sin).strip()


# --------------------------------------------------------------------------- mode 1: duplicates
def auditar(dias: int = 1, min_chars: int = 60):
    """Normalized lines repeated inside the skills modified in the last `dias` days."""
    skills = _skills_dir()
    desde = (datetime.datetime.now() - datetime.timedelta(days=dias)).timestamp()
    mods = [f for f in glob.glob(os.path.join(skills, "**", "SKILL.md"), recursive=True)
            if os.path.isfile(f) and os.path.getmtime(f) >= desde]
    problemas = []
    for f in mods:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lineas = [l.strip() for l in fh.read().splitlines()]
        except Exception:
            continue
        cuenta = collections.Counter(n for n in (_norm(l) for l in lineas) if len(n) >= min_chars)
        dups = {n: c for n, c in cuenta.items() if c >= 2}
        if dups:
            nombre = os.path.basename(os.path.dirname(f))
            ejemplo = list(dups)[0][:160]
            problemas.append({"skill": nombre, "archivo": f, "duplicados": len(dups),
                              "veces": sum(dups.values()), "ejemplo": ejemplo})
    return {"revisadas": len(mods), "con_duplicados": len(problemas), "detalle": problemas}


def levantar_banderas(res):
    n = 0
    for p in res["detalle"]:
        cmd = [sys.executable, FLAG,
               "--deficit", "The skill %s has %d duplicated lessons (%d repeated lines): the same "
               "lesson written more than once, probably by two writing loops."
               % (p["skill"], p["duplicados"], p["veces"]),
               "--tried", "read the file modified today",
               # EXPLICIT destination with the `skill:` prefix: the curator resolves it by folder
               # name and patches that SKILL.md directly. Free text never routed, so every night
               # created a new page carrying the same still-open problem.
               "--suggest", "skill:%s — consolidate the duplicated lessons in a single one inside "
               "this skill" % p["skill"],
               "--agent", AGENT, "--kind", "stale"]
        if subprocess.run(cmd, capture_output=True).returncode == 0:
            n += 1
    return n


# -------------------------------------------------------------------- mode 2: inventory (surplus)
def _hermes_config_path() -> str:
    """Where the disabled-skill lists live. Env var with default, never a hard-coded path.

    Precedence: KF_HERMES_CONFIG, then HERMES_CONFIG, then HERMES_CONFIG_PATH, then
    $HERMES_HOME/config.yaml, then ~/.hermes/config.yaml. A file that does not exist is not an error: the caller treats it as
    "no skill disabled by configuration".
    """
    for var in ("KF_HERMES_CONFIG", "HERMES_CONFIG", "HERMES_CONFIG_PATH"):
        v = (os.environ.get(var) or "").strip()
        if v:
            return os.path.abspath(v)
    hh = (os.environ.get("HERMES_HOME") or "").strip()
    if hh:
        return os.path.join(os.path.abspath(hh), "config.yaml")
    try:
        base = os.path.expanduser("~")
    except Exception:
        base = os.getcwd()
    if not base or base == "~":
        base = os.getcwd()
    return os.path.join(base, ".hermes", "config.yaml")


def _names(value) -> set:
    """Config value -> set of skill names (None is empty; a bare string is one item)."""
    if value is None:
        return set()
    if isinstance(value, str):
        value = [value]
    try:
        return {str(v).strip() for v in value if str(v).strip()}
    except TypeError:
        return set()


def _disabled_skill_names() -> set:
    """Skills already kept out of an index by configuration.

    Reads `skills.disabled` (every platform) plus each `skills.platform_disabled.<platform>`
    bucket from the Hermes config: another mechanism already manages those, so the inventory must
    not claim them as surplus. Fail open: no file, no yaml module, bad YAML or an unexpected
    shape all yield an empty set.
    """
    ruta = _hermes_config_path()
    if not os.path.isfile(ruta):
        return set()
    try:
        import yaml
        with open(ruta, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
    except Exception:
        return set()
    if not isinstance(cfg, dict):
        return set()
    skills_cfg = cfg.get("skills") if isinstance(cfg.get("skills"), dict) else {}
    fuera = _names(skills_cfg.get("disabled"))
    por_plataforma = skills_cfg.get("platform_disabled")
    if isinstance(por_plataforma, dict):
        for bucket in por_plataforma.values():
            fuera |= _names(bucket)
    return fuera


def _load_usage(ruta: str):
    """(telemetry dict, reason). `reason` is empty ONLY for a fully readable file (fail open)."""
    if not os.path.isfile(ruta):
        return None, "no usage telemetry available (%s not found)" % USAGE_FILE
    try:
        with open(ruta, encoding="utf-8", errors="replace") as fh:
            datos = json.load(fh)
    except Exception:
        return None, "no usage telemetry available (%s is not valid JSON)" % USAGE_FILE
    if not isinstance(datos, dict):
        return None, "no usage telemetry available (unexpected %s shape)" % USAGE_FILE
    return datos, ""


def _skill_dirs(skills: str):
    """(relative path, directory, malformed count) for every active SKILL.md
    plus the archived count of `.archive/`.

    Glob does not descend into dot-directories, so `.archive/` is walked explicitly: archived
    skills are reported as excluded instead of silently dropping out of the report. A skill whose
    folder is literally named SKILL.md (broken layout seen in the wild) is unwrapped to its parent
    folder, which is the name a reader would recognize it by.
    """
    activas, malformadas, vistos = [], 0, set()
    archivadas = 0
    for ruta in sorted(glob.glob(os.path.join(skills, "**", "SKILL.md"), recursive=True)):
        if not os.path.isfile(ruta):
            continue  # the pattern also matches a DIRECTORY named SKILL.md
        direct = os.path.dirname(ruta)
        rel = os.path.relpath(direct, skills).replace(os.sep, "/")
        if rel == ARCHIVE_DIR or rel.startswith(ARCHIVE_DIR + "/"):
            archivadas += 1
            continue
        if os.path.basename(direct) == SKILL_FILE:
            malformadas += 1
            direct = os.path.dirname(direct)
            rel = os.path.relpath(direct, skills).replace(os.sep, "/")
        if rel in vistos:
            continue
        vistos.add(rel)
        activas.append((rel, direct))
    for ruta in sorted(glob.glob(os.path.join(skills, ARCHIVE_DIR, "**", SKILL_FILE),
                                 recursive=True)):
        if os.path.isfile(ruta):
            archivadas += 1
    return activas, archivadas, malformadas


def _record(usage: dict, rel: str, nombre: str):
    """Telemetry record for a skill: exact relative path first, then the bare skill name (the
    sidecar is keyed by skill name; older records are path-qualified)."""
    rec = usage.get(rel)
    if isinstance(rec, dict):
        return rec
    rec = usage.get(nombre)
    return rec if isinstance(rec, dict) else None


def _observed(rec) -> bool:
    """Did telemetry ever record ANYTHING about this skill?

    `curator adopt` seeds a record with every counter at zero and no timestamps. That
    record proves the skill exists, not that anyone looked at it — so it must not be
    counted as "loaded and declined".
    """
    if not isinstance(rec, dict):
        return False
    return bool((rec.get("use_count") or 0) > 0
                or (rec.get("view_count") or 0) > 0
                or (rec.get("patch_count") or 0) > 0
                or rec.get("last_used_at")
                or rec.get("last_viewed_at")
                or rec.get("last_patched_at"))


def _never_used(rec) -> bool:
    """Zero RECORDED use, where "recorded" means the skill was actually OBSERVED.

    Three states, and only the middle one is a surplus signal:

    | Record state | Meaning | Candidate? |
    |---|---|---|
    | no record | never tracked | no (untracked) |
    | record with every counter at zero | seeded placeholder (`curator adopt` writes one) — the skill was never offered, so nobody declined it | no (`unobserved`) |
    | record with any activity but `use_count == 0` | the model saw it and did not load it | **yes** |

    The last row is the only one that is evidence. `view_count > 0` with `use_count == 0`
    means the skill was visible in the index and went unused; everything else is a gap in
    the telemetry, and this auditor must not turn a gap into a verdict.
    """
    if rec is None:
        return False
    if (rec.get("use_count") or 0) > 0 or rec.get("last_used_at"):
        return False
    # No use recorded. Candidate ONLY if the skill was actually observed — i.e. the model
    # saw it in the index and declined it. A record with no observation at all is a seeded
    # placeholder (adopt writes one), not a measurement.
    return _observed(rec)


def _open_surplus_names() -> set:
    """Skill names that ALREADY hold an open kind=surplus flag (nothing is raised twice)."""
    nombres = set()
    try:
        registros = fk.load(days=FLAG_LOOKBACK_DAYS)
    except Exception:
        return nombres
    for rec in registros:
        if rec.get("status") != "open" or rec.get("kind") != "surplus":
            continue
        sug = str(rec.get("suggest") or "")
        if not sug.lower().startswith(SUGGEST_PREFIX):
            continue
        resto = sug.split(":", 1)[1].strip()
        hit = re.match(r"[^\s,;]+", resto)
        if hit:
            nombres.add(hit.group(0).lower())
    return nombres


def _raise_surplus_flags(nombres) -> int:
    """One kind=surplus flag per candidate, written through flag_knowledge.add (single writer)."""
    n = 0
    for nombre in sorted(nombres):
        try:
            fk.add(deficit=("skill '%s' occupies the prompt index with no recorded use "
                            "(use_count=0, never loaded): it does not earn its place.") % nombre,
                   tried="cross-checked %s telemetry against the SKILL.md files on disk"
                         % USAGE_FILE,
                   suggest="%s %s — review and move to %s/ (the auditor never moves it)"
                           % (SUGGEST_PREFIX, nombre, ARCHIVE_DIR),
                   agent=AGENT, source=SOURCE, kind="surplus")
            n += 1
        except Exception:
            continue  # fail open: one bad flag must not abort the report
    return n


def inventario(flag: bool = False) -> dict:
    """Cross-check telemetry against the skill tree. READ-ONLY: it reports and, with `flag`,
    raises flags; it never moves, archives or edits a SKILL.md."""
    skills = _skills_dir()
    report = {
        "mode": "inventario",
        "skills_dir": skills,
        "telemetry": False,
        "telemetry_file": os.path.join(skills, USAGE_FILE),
        "telemetry_records": 0,
        "skills_on_disk": 0,
        "archived_on_disk": 0,
        "malformed_layout": 0,
        "candidates": [],
        "excluded": {"used": 0, "pinned": 0, "disabled": 0, "archived": 0,
                     "already_flagged": 0, "untracked": 0, "unobserved": 0},
        "flag_requested": bool(flag),
        "flags_raised": 0,
        "reason": "",
    }
    if not os.path.isdir(skills):
        report["reason"] = "skills directory not found: %s" % skills
        return report

    usage, motivo = _load_usage(report["telemetry_file"])
    if usage is None:
        report["reason"] = motivo
        return report  # fail open: nothing to compare against, so no candidate and no flag
    report["telemetry"] = True
    report["telemetry_records"] = len(usage)

    activas, archivadas, malformadas = _skill_dirs(skills)
    report["skills_on_disk"] = len(activas)
    report["archived_on_disk"] = archivadas
    report["malformed_layout"] = malformadas
    report["excluded"]["archived"] = archivadas

    deshabilitadas = _disabled_skill_names()
    ya_flaggeadas = _open_surplus_names() if flag else set()

    candidatas = []
    for rel, direct in activas:
        nombre = os.path.basename(direct)
        rec = _record(usage, rel, nombre)
        if rec is None:
            # No telemetry record: UNTRACKED, not unused. Reported, never a candidate.
            report["excluded"]["untracked"] += 1
            continue
        observada = _observed(rec)
        if not _never_used(rec):
            # `used` = loaded (or at least stamped as used); `unobserved` = a record with no
            # activity at all (adopt seeds these), where "unused" cannot be concluded.
            report["excluded"]["used" if observada else "unobserved"] += 1
            continue
        if rec.get("pinned"):
            report["excluded"]["pinned"] += 1      # a pinned skill is never flagged
            continue
        if rec.get("archived_at") or rec.get("state") == "archived":
            report["excluded"]["archived"] += 1
            continue
        if nombre in deshabilitadas:
            report["excluded"]["disabled"] += 1        # another mechanism already manages it
            continue
        if nombre.lower() in ya_flaggeadas:
            report["excluded"]["already_flagged"] += 1  # an open surplus flag already exists
            continue
        candidatas.append(nombre)

    report["candidates"] = sorted(candidatas)
    if flag and report["candidates"]:
        report["flags_raised"] = _raise_surplus_flags(report["candidates"])
    return report


def _print_inventario(r: dict) -> None:
    print("INVENTORY AUDIT (read-only: no skill is edited, moved or archived)")
    print("  skills directory         : %s" % r["skills_dir"])
    if r["reason"]:
        print("  telemetry                : %s" % r["reason"])
        print("  candidates (kind=surplus): 0")
        print("  skills without recorded use: (none: without telemetry there is no way to tell "
              "'never used' from 'never recorded')")
        print("  flags raised             : 0")
        return
    print("  telemetry                : %s (%d records)"
          % (r["telemetry_file"], r["telemetry_records"]))
    print("  skills on disk (active)  : %d" % r["skills_on_disk"])
    print("  already archived         : %d" % r["archived_on_disk"])
    if r.get("malformed_layout"):
        print("  malformed layout         : %d (folder named %s; treated as its parent folder)"
              % (r["malformed_layout"], SKILL_FILE))
    print("  excluded from candidacy  : used=%d pinned=%d disabled-by-config=%d archived=%d "
          "already-flagged=%d untracked=%d unobserved=%d"
          % (r["excluded"]["used"], r["excluded"]["pinned"], r["excluded"]["disabled"],
             r["excluded"]["archived"], r["excluded"]["already_flagged"],
             r["excluded"].get("untracked", 0), r["excluded"].get("unobserved", 0)))
    ciego = r["excluded"].get("untracked", 0) + r["excluded"].get("unobserved", 0)
    if ciego:
        print("  no measurable            : %d skill(s) carry no observation (untracked=%d, "
              "seeded-but-never-offered=%d). A gap in telemetry is NOT evidence of disuse; "
              "they are excluded." % (ciego, r["excluded"].get("untracked", 0),
                                      r["excluded"].get("unobserved", 0)))
    print("  candidates (kind=surplus): %d" % len(r["candidates"]))
    print("  skills seen and never loaded:")
    for nombre in r["candidates"]:
        print("    - %s" % nombre)
    if r["flag_requested"]:
        print("  flags raised             : %d" % r["flags_raised"])
    else:
        print("  flags raised             : 0 (report only; pass --flag to raise them)")


def _salida_duplicados(res: dict) -> dict:
    """Additive English view of the legacy counters, for `--json`."""
    return {"mode": "duplicates", "reviewed": res["revisadas"],
            "with_duplicates": res["con_duplicados"], "findings": res["detalle"]}


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Read-only skill auditor: duplicated lessons, or an inventory of the skills "
                    "that do not earn their place in the prompt index.")
    ap.add_argument("--dias", type=int, default=1,
                    help="duplicate-audit window, in days (ignored by --inventario)")
    ap.add_argument("--flag", action="store_true",
                    help="raise one flag per finding (report-only otherwise)")
    ap.add_argument("--inventario", action="store_true",
                    help="cross-check %s telemetry against the SKILL.md files on disk; with "
                         "--flag it raises kind=surplus flags" % USAGE_FILE)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()

    if a.inventario:
        rep = inventario(flag=a.flag)
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
        else:
            _print_inventario(rep)
        return 0  # fail open by design: a data problem never becomes a non-zero exit

    res = auditar(a.dias)
    if a.json:
        print(json.dumps(_salida_duplicados(res), ensure_ascii=False, indent=1))
        return 0
    print("SKILL AUDIT (duplicate lessons)")
    print("  reviewed            : %d" % res["revisadas"])
    print("  with duplicates     : %d" % res["con_duplicados"])
    for p in res["detalle"][:10]:
        print("   - %-38s dup=%-2d times=%-3d %s"
              % (p["skill"], p["duplicados"], p["veces"], p["ejemplo"][:70]))
    if a.flag and res["detalle"]:
        print("  flags raised        : %d" % levantar_banderas(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
