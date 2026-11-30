# knowledge-factory

Hermes plugin implementing the **flag -> curate -> store** circuit of the
"knowledge factory" method (Harrison Chase / LangChain): today's work corrects
tomorrow's knowledge.

## What it contributes

| Part | Where it lives |
|---|---|
| **Flag** (the agent raises a hand) | this plugin's `flag_knowledge` tool |
| **Curator** (turns flags into knowledge) | `tools/curator.py` + nightly cron |
| **Store** | `wiki` (local Markdown) or a configurable repository with `pages/` |
| **Procedural memory** | Hermes skills (`KF_SKILLS_DIR`) |

## Install

```bash
hermes plugins install https://github.com/Avakiano/knowledge-factory.git
```

URL install with Git provenance (pinnable with `hermes plugins pack export`). KF arrives **educated by default**: `KF_KNOWLEDGE_BACKEND=wiki` and a local store under `~/.hermes/knowledge-factory/wiki`. In CI, `hermes plugins install <URL> --no-deps` leaves the plugin downloaded but **suspended (disabled)**.

## Works with any Markdown wiki

KF is **standalone out of the box**: its `wiki` adapter writes `<KF_KNOWLEDGE_STORE>/wiki/<category>/<slug>.md` with portable frontmatter into any Markdown wiki you already use; point `KF_KNOWLEDGE_STORE` at that wiki root and use `KF_WIKI_VENTURE` to tag pages. No companion plugin is required — a companion wiki plugin is optional (private, on request) and only adds search/lint/ingest tooling. The `external` adapter remains an opt-in alternative.

```bash
hermes plugins validate .    # local checkout validation
hermes plugins list
```

With no configuration, data goes to `~/.hermes/knowledge-factory/`. For another tenant:

```bash
export KF_HOME=./kf-home KF_STORE_DIR=./flags
export KF_KNOWLEDGE_BACKEND=wiki KF_KNOWLEDGE_STORE=./kf-home/wiki
```

## Usage (from the agent)

```
flag_knowledge(deficit="missing how to check the HTS balance",
               tried="store search, skill payment-verification",
               suggest="domain/payments/hts-balance",
               kind="gap")
```

## Variables

- `KF_STORE_DIR` — canonical flags directory (default `~/.hermes/knowledge-factory/flags`)
- `KF_KNOWLEDGE_BACKEND` — `wiki` (default) or `external` (optional repository adapter)
- `KF_KNOWLEDGE_STORE` — store root; `KF_EXTERNAL_STORE_DIR` for the optional repository
- `KF_STORE_SYNC_BIN` — sync CLI for the external backend (default: the adapter's)
- `KF_ENABLED` — `0` disables the tool without uninstalling
- `KF_MAX_FLAGS_PER_SESSION` — open-flag cap before deduplication (default 5)

## Tested with LLM Wiki

Real E2E run (2026-11-30) on a **temporary clone** of the wiki repo (the live data wiki was not touched):

```text
backend wiki:     OK PAGE wiki-concepts-kf-wiki-e2e-demo-venture-20261130t121415.md | new=True
                  frontmatter venture=demo-venture / status=active
                  wiki_db.py lint -> 0 without frontmatter / 0 orphans / 0 broken links (0/0/0)
                  flag status=resolved -> page: wiki-concepts-kf-wiki-e2e-demo-venture-...
                  git commit in the clone: 3cf2efe
backend external: OK PAGE demo-venture-external-e2e-20261130t121507.md | commit=True | sync_rc=0
                  mock sync CLI (tempdir) received sync --source default
                  git commit in the store: df1d081 | flag status=resolved
```

The wiki is the **recommended** path, not the only one: both adapters close the flag only after publishing.

## Guarantees

- **Fail-open**: any error leaves Hermes intact.
- **Zero turn latency**: the tool only appends to a file. Curation happens
  at night, never in the working agent's turn.
- **Deduplication**: one flag per gap; if one is already open, it is returned instead of duplicated.
