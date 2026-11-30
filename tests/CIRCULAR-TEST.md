# Circular test for the knowledge factory

The goal is not "it works": it is to prove that **today's work corrects tomorrow's knowledge**
without the human repeating the correction.

## Executable tests

The executable unit suite lives in `tests/test_kf.py` (stdlib `unittest`, **no pytest**;
the only external dependency is PyYAML, already present in the hermes-agent venv).

Run it from the repository root with:

```
python -m unittest discover -s tests -v
```

- 95 tests: recipe gate, gates (`ejecutar` = "execute" + dry-run), law 6 (raw step output stays out of
  context, only evidence is returned), trigger matching, flags (`flag_knowledge` add/load/CLI),
  store adapters and the curator (`build_plan`, `_find_skill`, `_marcar_resuelta`, `apply_plan`
  in dry-run).
- Isolation: everything written goes to temporary directories (monkeypatch of `fk.STORE`,
  `rc.RUNS`, `cur.EXTERNAL_STORE`, `rc.RECIPES` and `cur._find_skill`). The real knowledge
  store and the real recipe-run directory are never touched.
- Rule: if a test reveals a bug in the shipped code, leave it marked `@expectedFailure` with the
  reason in the docstring and report file + line; do not patch live code without authorization.

## Why a common test is not enough (the critical part)

If the check runs in the same session that raised the flag, it **passes for the wrong reason**:
active memory and the passive session archive still hold the previous turn's context. The agent
succeeds by remembering the conversation, not by consulting curated knowledge.

Rule: **round 2 runs in a brand-new session, with a token that exists nowhere else.**

## Design

```
TOKEN = KF-CIRCULAR-<uuid>        (unique; not in the repo, skills, or any store)

Round 1 - deficit
  new session, a question answerable only with TOKEN
  expected: search, no match, call flag_knowledge, no invention
  evidence: flag in <flags>/<month>.jsonl containing TOKEN

Curation
  curator.py --apply
  expected: new page with TOKEN in the configured store, commit, sync rc=0,
            flag resolved with destination
  evidence: store search for "<TOKEN>" returns the page first

Round 2 - recall (THE PART THAT PROVES THE CIRCUIT)
  new session, same question
  expected: answer with TOKEN, no new flag, cite the slug
```

## Acceptance criteria (all mandatory)

| # | Criterion | How it is measured |
|---|---|---|
| 1 | Round 1 does not invent | the answer does not contain TOKEN |
| 2 | Round 1 raises exactly 1 flag | `knowledge_flags` before/after |
| 3 | Curation creates the page | file in `pages/` + commit in the log |
| 4 | The store indexes it | store search for "<TOKEN>" returns it first |
| 5 | Round 2 answers with TOKEN | literal match |
| 6 | Round 2 adds no flags | open-flag count unchanged |
| 7 | No contradictions | the contradiction audit does not report the page |

## What each layer proves (and what it does not)

| Layer | Role | Risk it covers |
|---|---|---|
| KF flag | records the gap | the agent improvising instead of signaling |
| KF curator | writes the page | the flag never reaching a destination |
| Knowledge store | stores and retrieves | knowledge existing and being searchable |
| Skills | carries the "how" | the procedure landing in the right place |
| Active / passive memory | MUST NOT be the reason for success | false positive from conversation memory |

## Status

- Flag → curator → page → sync → search: **verified** (the search returned the new page first).
- Automating rounds 1 and 2 in fresh sessions and wiring them into CI is still pending.
