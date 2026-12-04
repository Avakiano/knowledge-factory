# Knowledge Factory

Turn Hermes's skill catalog into a deterministic, self-healing Knowledge Factory.
Explicit deficit flagging, anti-sprawl nightly curation, and gate-checked YAML recipes — zero latency on the turn, zero skill bloat.

[![CI](https://github.com/Avakiano/knowledge-factory/actions/workflows/tests.yml/badge.svg)](https://github.com/Avakiano/knowledge-factory/actions/workflows/tests.yml)
[![tests](https://img.shields.io/badge/tests-98%20passing-brightgreen)](#development)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Hermes Agent Plug-in](https://img.shields.io/badge/Hermes%20Agent-Plug--in-7C3AED.svg)](https://hermes-agent.nousresearch.com/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Plugin version](https://img.shields.io/badge/plugin-v0.1.0-orange.svg)](https://github.com/Avakiano/knowledge-factory/releases/tag/v0.1.0)
[![Repo language](https://img.shields.io/github/languages/top/Avakiano/knowledge-factory.svg)](https://github.com/Avakiano/knowledge-factory)
[![Package type](https://img.shields.io/badge/package-native%20Hermes%20plugin-4B5563.svg)](https://hermes-agent.nousresearch.com/docs/)
[![Install](https://img.shields.io/badge/install-hermes%20plugins%20install-0052CC.svg)](#install)

**The agent that learns what it was missing.** Portable Hermes plugin + nightly curator: agents flag what they lacked, a curator turns flags into pages and skills, and the result lands in *your* knowledge store — a Markdown wiki by default, or an optional repository-backed adapter.

## Install

From any Hermes profile (no API keys, no pip dependencies, no author paths):

```bash
hermes plugins install https://github.com/Avakiano/knowledge-factory.git
```

The install is a URL install with Git provenance, so `hermes plugins pack export` can pin it to exact commit SHAs. Knowledge Factory comes **ready out of the box**: `KF_KNOWLEDGE_BACKEND=wiki` and a local store under `~/.hermes/knowledge-factory/wiki` — no CLI, no network, no external account.

In automated/CI installs use `hermes plugins install <URL> --no-deps`: the plugin is downloaded but left **suspended (disabled)** until an operator enables it, and every `KF_*` path can be redirected to temp dirs.

## Quickstart

```bash
git clone https://github.com/Avakiano/knowledge-factory.git && cd knowledge-factory
export KF_STORE_DIR=./flags KF_HOME=./kf-home KF_KNOWLEDGE_BACKEND=wiki KF_KNOWLEDGE_STORE=./kf-home/wiki
python -m unittest discover -s tests -v
hermes plugins validate .
```

`hermes plugins validate .` is the single official validation command. The `plugin/` and
`plugin.yaml` copies exist because Hermes URL installs load the plugin from a dedicated
`plugin/` directory; deploys sync the root files into those copies. No hardcoded author paths,
no required external CLI: with `KF_KNOWLEDGE_BACKEND=wiki` the curator writes Markdown into
`KF_KNOWLEDGE_STORE/wiki/` (categories: `people`, `companies`, `ops`, `architecture`, `entities`,
`concepts`, `comparisons`, `syntheses`) with portable frontmatter.

To publish through a repository-backed store instead, point the adapter at your own repo and, if needed, override the sync CLI:

```bash
export KF_KNOWLEDGE_BACKEND=external KF_KNOWLEDGE_STORE=/path/to/your/repo
export KF_EXTERNAL_STORE_DIR=/path/to/your/repo KF_STORE_SYNC_BIN=your-sync-cli
# the repo must have pages/; the curator commits and syncs, and closes the flag only on success.
```

All paths default to a home-relative root (`~/.hermes/knowledge-factory`), overridable by env; the recipes and plugin code that ship with the plugin are derived from the module location. Flags live in `KF_STORE_DIR` (default `~/.hermes/knowledge-factory/flags`). `KF_FLAG_DIR`/`KF_FLAGS_DIR` remain aliases, in that precedence order.

Full guide: [docs/STEP-BY-STEP-GUIDE.md](docs/STEP-BY-STEP-GUIDE.md). Contract and design decisions:
[docs/CONTRACT-KF.md](docs/CONTRACT-KF.md).

## Works with any Markdown wiki

Knowledge Factory is **standalone out of the box**: it writes curated Markdown into `KF_KNOWLEDGE_STORE`, with no companion plugin, CLI, network or account required. It works with any compatible Markdown/FTS5 knowledge store (KF_KNOWLEDGE_STORE). Point `KF_KNOWLEDGE_STORE` at the root of **any Markdown wiki** you already use and set `KF_WIKI_VENTURE` to tag pages with a `venture` value. The emitted pages use portable frontmatter (`type`, `venture`, `status`, `updated`, `sources`). The `external` adapter remains available as an opt-in alternative (see [Tested with LLM Wiki](#tested-with-llm-wiki)).

## Why install this if Hermes already has a Learning Loop & Curator?

Hermes's built-in learning loop is great at capturing ad-hoc lessons, and hermes curator is great at pruning unused skills after 30–90 days. Knowledge Factory solves what happens in between:

- Catalog ≠ Plan (Deterministic Recipes): agentskills.io skills don't define execution order. KF adds declarative, Git-auditable orchestration with boolean gates, deterministic triggers (no LLM guessing), verifiable evidence, and strict token budgets—passing intermediate data via files so your context window stays clean.
- Explicit Flags, Not Post-Hoc Guessing (flag_knowledge): Instead of hoping a background review guesses what went wrong, agents explicitly flag missing or broken knowledge mid-task without mutating the knowledge base live.
- Anti-Sprawl Curation: KF never auto-spawns duplicate skills. Its nightly curator patches existing SKILL.md files (with a before/after SHA-256 ledger) and routes domain facts to Markdown pages—breaking past the 2,200-char MEMORY.md cap.
- Built for Local Models & Any Memory Provider: Works alongside native memory or any memory provider the plugin is pointed at. Fail-open, zero extra embedders, deterministic validation before execution.

## Works alongside native memory or any memory provider

Knowledge Factory complements whatever memory you already run — native memory, an active-memory provider, a passive session archive, or any other store — without replacing it. It writes curated pages and skill patches through a four-method `KnowledgeStore` adapter:

| `KF_KNOWLEDGE_BACKEND` | `KF_KNOWLEDGE_STORE` | Behavior |
|---|---|---|
| `wiki` (aliases `markdown`, `filesystem`, `fs`, `llm-wiki`; default) | any directory | writes `<store>/wiki/<category>/<slug>.md` with llm-wiki frontmatter; no git, no CLI, no network; writing the file *is* publishing |
| `external` | a repository with `pages/` | writes the page, `git add` + `git commit`, then the configured sync CLI; the flag closes **only** if both succeed |

Out of the box everything lives under `~/.hermes/knowledge-factory/` on Linux, macOS and Windows. A new backend only has to implement the protocol and be selected in `kf_store.build_store()`; nothing in `curator.py`, the hook, or the tools assumes a particular memory product. `KF_DOMAIN_SINK`/`KF_KNOWLEDGE_DIR` remain compatibility aliases of the backend/store pair.

## Prior art and positioning

This plugin does not claim to be first in any of its building blocks. On the Hermes plugin
catalog (desktop memory curators like `hermes-dreaming`/`oneiros`, skill governors like
`fledge`/`skill-workshop`, and deterministic recipe runners like `physis`/`hermes-workflows`)
each covers about one third of this pipeline. Knowledge Factory's claim is narrower and honest:
**one integrated pipeline** (explicit deficit flags -> anti-sprawl nightly curation with a
SHA-256 ledger -> YAML recipes with boolean gates) pointed at *any* markdown knowledge store,
with per-project `venture` scoping. The wiki layer itself has prior art we respect — use
whichever compiled wiki you already have; this plugin writes to any of them (see
`KF_KNOWLEDGE_BACKEND`).

## Tested with LLM Wiki

Real end-to-end run on 2026-11-30, against a **temporary clone** of an LLM Wiki repo (the live data wiki was never touched). Both adapters were exercised with the same flag → plan → real-curator → verification flow. Output truncated to the essential lines; paths shortened to `<tmp>`. Command arguments and tool output below are shown in English.

<details>
<summary>View full E2E run (traces, lint, commits and flag closure)</summary>

**Recommended path — backend `wiki` (no CLI, no git, no network).** Store = clone root, so the page lands in the clone's `wiki/concepts/`:

```text
$ export KF_KNOWLEDGE_BACKEND=wiki KF_KNOWLEDGE_STORE=<tmp>/wiki-clone KF_WIKI_VENTURE=demo-venture
$ python tools/flag_knowledge.py --deficit "Missing E2E integration page KF -> LLM Wiki for demo-venture" \
    --tried "wiki_db.py search 'demo-venture' returned no results" --suggest "wiki/concepts/kf-wiki-e2e-demo-venture" --agent e2e
flag recorded: 2026-11-30T12:14:15 -> <tmp>/flags/2026-11.jsonl
$ python tools/curator.py --plan --out plan.json
plan written: <tmp>/plan.json | items: 1
  action=create target=wiki/concepts/kf-wiki-e2e-demo-venture flag_ts=2026-11-30T12:14:15
$ python tools/curator.py --apply          # REAL mode (no --dry-run)
OK   PAGE wiki-concepts-kf-wiki-e2e-demo-venture-20261130t121415.md | new= True | commit= None | sync_rc= None
$ sed -n '1,7p' <tmp>/wiki-clone/wiki/concepts/wiki-concepts-kf-wiki-e2e-demo-venture-20261130t121415.md
---
type: concepts
title: Missing E2E integration page KF -> LLM Wiki for demo-venture
venture: demo-venture
status: active
sources:
  - 2026-11-30T12:14:15
$ python <tmp>/wiki-clone/scripts/wiki_db.py rebuild
[OK] SQLite FTS5 index rebuilt: 82 documents -> .wiki-cache/wiki.sqlite
$ python <tmp>/wiki-clone/scripts/wiki_db.py lint
=== LLM WIKI LINT REPORT ===
Total pages in wiki/: 59
Without frontmatter or without 'venture': 0        <- 0
Missing from index.md (orphans): 0                 <- 0
Broken relative links: 0                           <- 0   => lint 0/0/0
$ git -C <tmp>/wiki-clone commit -m "e2e(kf): demo-venture page curated by KF via wiki backend"
[main 3cf2efe] e2e(kf): demo-venture page curated by KF via wiki backend
 2 files changed, 20 insertions(+)
$ cat <tmp>/flags/2026-11.jsonl
{"ts":"2026-11-30T12:14:15", ..., "status":"resolved", "resolved_by":"curator",
 "resolution_target":"page: wiki-concepts-kf-wiki-e2e-demo-venture-20261130t121415.md"}
```

**Also tested — backend `external` (opt-in repository adapter, wiki is NOT the only sink).** A mock sync CLI binary in a tempdir recorded the sync call; the store was a temp git repo with `pages/`:

```text
$ export KF_KNOWLEDGE_BACKEND=external KF_KNOWLEDGE_STORE=<tmp>/external-repo \
    KF_STORE_SYNC_BIN=<tmp>/bin/kf-store-sync
$ python tools/flag_knowledge.py --deficit "Missing E2E page with external backend mock sync CLI" ...
flag recorded: 2026-11-30T12:15:07 -> <tmp>/flags/2026-11.jsonl
$ python tools/curator.py --apply
OK   PAGE demo-venture-external-e2e-20261130t121507.md | new= True | commit= True | sync_rc= 0
$ cat <tmp>/bin/kf-store-sync_calls.jsonl
{"ts":"2026-11-30T12:15:07","argv":["sync","--source","default"]}
$ git -C <tmp>/external-repo log -1 --oneline
df1d081 knowledge-factory: Missing E2E page with external backend mock sync CLI
$ cat <tmp>/flags/2026-11.jsonl | tail -1
{..., "status":"resolved", "resolution_target":"page: demo-venture-external-e2e-20261130t121507.md"}
```

Both flags closed **only** after successful publication; the wiki run needed no external CLI and the external run committed + synced before closing. See [docs/CONTRACT-KF.md](docs/CONTRACT-KF.md) §3.4 for the single closure contract.

</details>

## The HARD RULE is tenant-owned (and disclosable)

Every turn, before the model call, the `pre_llm_call` hook injects one context block. Its first
part is a **HARD RULE** that is *yours*, not hardcoded behavior you cannot see: never end the turn
asking about your own work ("should I apply?", "route 1, 2 or 3?"); send long/multi-step work to
`delegate_task` in the background without asking; finish with result + evidence + next step already
running; ask only about platform, irreversible deletion, credentials, commercial scope, or a name
to be coined. The shipped default is English (the original Spanish wording is preserved in the
source). The block also carries a **Nudge** to use `flag_knowledge` when knowledge is missing or
stale (up to 3 open flags), and on the first turn only, a recipe suggestion when the message
matches a trigger.

Configuration of the rule (all in `plugin.yaml` / `config_schema`):

| Variable | Default | Effect |
|---|---|---|
| `KF_RULE_TEXT` | the rule above (also exported as `DEFAULT_RULE_TEXT` / `HARD_RULE`) | exact text injected each turn; `\n` is honored |
| `KF_RULE_REASON` | `tenant default` | reason recorded in the injection log; `KF_RULE_MOTIVO` is a silent legacy alias |
| `KF_PROFILES` | `default` | CSV of profiles where the rule applies; replaces hardcoded lane detection |
| `KF_HOOK_ENABLED` | `1` | set **`0`** to stop injecting the rule (the plugin's tools still work) |

`KF_ENABLED=0` disables `flag_knowledge` (the tool answers `success=false`); `KF_HOOK_ENABLED=0`
only disables the rule injection. Restart Hermes after changing any `KF_*`: the hook and tools read
them at import time.

## Configuration reference

| Variable | Default | Purpose |
|---|---|---|
| `KF_HOME` | `~/.hermes/knowledge-factory` | root for skills/runs/external store/cron/wiki |
| `KF_STORE_DIR` | `~/.hermes/knowledge-factory/flags` | canonical flags directory (wins over both aliases) |
| `KF_FLAG_DIR`, `KF_FLAGS_DIR` | — | legacy aliases of `KF_STORE_DIR` |
| `KF_LEDGER` | `<store_dir>/_curator_ledger.jsonl` | append-only ledger of curator mutations |
| `KF_SKILLS_DIR` | `<KF_HOME>/skills` | skills tree the curator may patch |
| `KF_HERMES_CONFIG` | `$HERMES_HOME/config.yaml`, else `~/.hermes/config.yaml` | Hermes config read by `skills_audit --inventario` for `skills.disabled` / `skills.platform_disabled` |
| `KF_RECIPES_DIR` | `<plugin>/recipes` | recipes shipped with the plugin |
| `KF_RUNS_DIR` | `<KF_HOME>/runs` | recipe runs |
| `KF_RECIPES_PATH` | `<plugin>/tools/recipe_tool.py` | recipe tool, derived from the module; `KF_RECETARIO_PATH` is a silent legacy alias |
| `KF_EXTERNAL_STORE_DIR` | `<KF_HOME>/external-store` | optional repository-backed store |
| `KF_STORE_SYNC_BIN` | adapter default | sync CLI used by the external backend |
| `KF_CRON_JOBS` | `<KF_HOME>/cron/jobs.json` | cron registration |
| `KF_PIPELINE_CMD` | *(unset)* | command substituted into `{{pipeline}}` in production recipes |
| `KF_HERMES_BIN`, `KF_PLUGIN_PATH`, `KF_TOOLS_DIR`, `KF_SCRIPTS_DIR`, `KF_PYTHON` | `hermes` / module-derived | overrides for `make doctor` / `make install` |
| `KF_ENABLED`, `KF_MAX_FLAGS_PER_SESSION` | `1`, `5` | plugin kill switch / dedupe pressure |

Every `KF_*` is declared in `plugin.yaml` under `config_schema` (sections
`plugins.entries.knowledge-factory.settings`) with type, default and description. The runtime
exports them as environment variables.

## What ships

| Tool | Purpose |
|---|---|
| `flag_knowledge` | agent reports a deficit (append-only, no network, no LLM) |
| `knowledge_flags` | list open flags |
| `knowledge_curate_plan` | deduplicated plan: target, action, source, changelog required |
| `knowledge_resolve` | close a flag with the reason and destination applied |

Plus `tools/curator.py` (nightly), `tools/skills_audit.py` (duplicate lessons, plus the
`--inventario` report of skills that do not earn their place in the index) and
`tools/recipe_tool.py` (recipe validator/executor).

## Design constraints (deliberate)

1. **Zero keys.** No external service, account, or network call in the turn.
2. **Zero turn latency.** Flagging is one local append.
3. **Zero silent writes.** Every curation item carries a source; closure requires a successful
   publish from the adapter.
4. **Fail-open.** A broken plugin never breaks the agent.
5. **Portable by construction.** No author paths: the repo checkout is the source of truth and
   the test suite runs green against temporary directories on any machine (CI: ubuntu, macOS and Windows,
   Python 3.11).

## Development

```bash
python -m unittest discover -s tests -v
hermes plugins validate .
```

`hermes plugins validate .` is the single official validation command. Live repo↔deployment dedup
is opt-in (`KF_TEST_LIVE_DEDUP=1`) and never runs in CI; the default suite compares only the
versioned copies inside this repository. The root `__init__.py` and `plugin.yaml` are synced to
`plugin/__init__.py` and `plugin/plugin.yaml` because Hermes URL installs load the plugin from
its own `plugin/` directory.

## Method and license

Method: the "knowledge factory" pattern described by **Harrison Chase** (LangChain) in
*[The Knowledge Factory](https://www.langchain.com/blog/knowledge-factory)* — adapted to Hermes:
skills as procedural memory, a semantic store, and the flag → curate → store circuit.

## Acknowledgments

Built to the [Hermes Agent](https://hermes-agent.nousresearch.com/) plugin specification by Nous Research. See the [Hermes Agent documentation](https://hermes-agent.nousresearch.com/docs/) and the [plugin marketplace](https://hermes-agent.nousresearch.com/docs/) for the plugin contract reference.

Thanks to Harrison Chase and LangChain for publishing the [Knowledge Factory method](https://www.langchain.com/blog/knowledge-factory) that inspired this implementation.

## License

MIT — see [LICENSE](LICENSE).
