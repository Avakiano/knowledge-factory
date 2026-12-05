# Changelog

All notable changes to Knowledge Factory are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.3] — 2026-12-05

### Fixed

- **The curator wrote the duplicate report inside the skill it was auditing — a
  self-referencing loop (#6).** `skills_audit.py` flags a skill whose lessons are
  duplicated; the curator turned that flag into a new `## Leccion curada` block
  *inside that same skill*; the auditor then counted the block as one more duplicate
  and raised another flag. Measured in production: `avak-work-discipline-corrections`
  accumulated **seven identical blocks** saying "this skill has duplicated lessons"
  — five copies of one version and two of another — and grew to 97,194 B. The system
  reported the defect by writing it into the defective file.

  A flag whose `suggest` points at the audited skill no longer produces a write: the
  plan marks it for review and `apply_plan` skips it, exactly as it already does for
  `kind: surplus`. `tests/test_regresiones_audit.py` pins the behaviour: running the
  auditor twice over a skill with known duplicates must not increase either the block
  count or the file size.

- **The curator failed silently when the configured knowledge sink was missing (#5).**
  With `KF_KNOWLEDGE_BACKEND` unset the default sink is `EXTERNAL_BACKEND = "gbrain"`,
  so on an install where that system is absent the run printed
  `ERROR no existe <store>/pages` interleaved with successful `OK SKILL` lines, never
  closed the affected flags — and still exited 0. A partial failure that reads as green.

  The plan phase now validates the sink before it emits a single item
  (`curator.validar_sumidero` -> `kf_store.validar_destino`): an unknown backend, a
  missing store root or a missing `pages/` directory abort the run, name the path and
  `KF_KNOWLEDGE_BACKEND` / `KF_KNOWLEDGE_STORE` in the **first** lines of output, and
  exit non-zero (`EXIT_SUMIDERO_INVALIDO = 2`). Separating the plan from `apply_plan`
  fails loud and early; the repository default is untouched (the backend varies per
  install) and `--mark-resolved` plus the library entry points keep their behaviour.

### Added

- `tests/test_issue5_plan_sink.py` — 14 unittest tests covering both sides of the
  contract: invalid store / invalid backend / missing `pages/` exit non-zero naming the
  path in the first lines (in-process and as a real subprocess), and a valid store keeps
  the previous behaviour (exit 0 and the same plan JSON). All fixtures are tempdirs.

## [0.2.2] — 2026-12-04

### Fixed

- **The audit flagged skills that had never been offered to the model.** v0.2.1 stopped
  treating a missing record as "unused", but that missed the second half: `curator adopt`
  seeds a record with every counter at zero. Those seeded records then read as
  `use_count == 0`, so adoption *recreated* the blind spot in a different shape — running
  the adopt took the candidate list from 15 back up to 785.

  `_never_used()` now requires an actual observation before it can call a skill surplus.
  A skill is a candidate only when telemetry shows it was *seen and declined*:

  | Record | Meaning | Candidate |
  |---|---|---|
  | no record | never tracked | no (`untracked`) |
  | every counter zero | seeded by `curator adopt`; never offered | no (`unobserved`) |
  | any activity, `use_count == 0` | seen, not loaded | **yes** |

### Added

- `excluded.unobserved` — records that exist but carry no observation, counted separately
  from `untracked` and never promoted to candidates.
- The report prints a single `no measurable` line summing both blind-spot buckets.

### Changed

- The candidate list header is now `skills seen and never loaded`, which is the only claim
  the data supports.

## [0.2.1] — 2026-12-04

### Fixed

- **The inventory audit flagged skills that are loaded on every turn.** A skill with no
  telemetry record was treated as `use_count == 0`, so `no record` and `never used` were
  the same verdict. They are not: the usage sidecar only covers the skills it has seen
  (246 of 1103 on the maintainer's install), so absence of a record is a blind spot.

  Reported candidates dropped from **890 to 15** on that install — and the 875 that
  disappeared included skills loaded on every single turn.

### Added

- `excluded.untracked` in the report and a JSON key of the same name. Skills with no
  telemetry record are counted and named as a blind spot instead of being silently
  promoted to candidates.

### Changed

- The report now prints `skills with zero RECORDED use`, and spells out that untracked
  skills are not candidates.

## [0.2.0] — 2026-12-04

### Added

- **Inventory audit (`kind: surplus`)** — the fifth flag kind. Where `gap`, `stale`,
  `wrong` and `missing_access` record knowledge that is missing or incorrect, `surplus`
  records knowledge that exists and should stop occupying the index.
- `skills_audit.py --inventario` cross-references skill telemetry (`.usage.json`)
  against the skills actually on disk and reports candidates: no recorded use, not
  pinned, not already archived, and not disabled by platform config.
- `skills_audit.py --json` for machine-readable output.
- `docs/CONTRACT-KF.md` §3.5 documents the inventory audit; §5 adds its acceptance
  criteria.

### Changed

- The curator never publishes a `surplus` flag. `build_plan` marks it `action: revisar`
  with `requiere_changelog: false`, `apply_plan` skips it, and the flag stays `open`
  until a human or the curator decides. The auditor detects; it does not act.

### Fixed

- The curator fell through to the page-publishing branch for `surplus` items and
  reported a publication that did not happen. Regression test added.

### Notes

- `surplus` is additive: existing flags, plans and sinks keep working unchanged.
- New installs without telemetry degrade cleanly — `--inventario` reports that no usage
  data is available and exits 0 rather than flagging everything.

## [0.1.0] — 2026-11-30

### Added

- Initial release. Four tools: `flag_knowledge`, `knowledge_flags`,
  `knowledge_curate_plan`, `knowledge_resolve`.
- `pre_llm_call` hook composing the hard rule and the open-flag nudge.
- Nightly curator runner (`tools/curator.py`) with provenance and a before/after ledger.
- Declarative recipes with a gatekeeper that validates before executing.
- Portable path resolution via `tools/kf_paths.py`; no hardcoded paths.

[Unreleased]: https://github.com/Avakiano/knowledge-factory/compare/v0.2.2...HEAD
[0.2.2]: https://github.com/Avakiano/knowledge-factory/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Avakiano/knowledge-factory/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Avakiano/knowledge-factory/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Avakiano/knowledge-factory/releases/tag/v0.1.0
