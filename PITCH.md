# Knowledge Factory — Marketplace Pitch

## Tagline

Turn Hermes's skill catalog into a deterministic, self-healing Knowledge Factory.
Explicit deficit flagging, anti-sprawl nightly curation, and gate-checked YAML recipes — zero latency on the turn, zero skill bloat.

## Why install this if Hermes already has a Learning Loop & Curator?

Hermes's built-in learning loop is great at capturing ad-hoc lessons, and hermes curator is great at pruning unused skills after 30–90 days. Knowledge Factory solves what happens in between:

- Catalog ≠ Plan (Deterministic Recipes): agentskills.io skills don't define execution order. KF adds declarative, Git-auditable orchestration with boolean gates, deterministic triggers (no LLM guessing), verifiable evidence, and strict token budgets—passing intermediate data via files so your context window stays clean.
- Explicit Flags, Not Post-Hoc Guessing (flag_knowledge): Instead of hoping a background review guesses what went wrong, agents explicitly flag missing or broken knowledge mid-task without mutating the knowledge base live.
- Anti-Sprawl Curation: KF never auto-spawns duplicate skills. Its nightly curator patches existing SKILL.md files (with a before/after SHA-256 ledger) and routes domain facts to Markdown pages—breaking past the 2,200-char MEMORY.md cap.
- Built for Local Models & Any Memory Provider: Works alongside native memory or any memory provider the plugin is pointed at. Fail-open, zero extra embedders, deterministic validation before execution.

## Works alongside native memory or any memory provider

KF is a producer of curated knowledge, not another memory engine. It complements native memory, an active-memory provider, a passive session archive, or any other store without replacing or duplicating them. Curation writes through a four-method store adapter configured by `KF_KNOWLEDGE_BACKEND` and `KF_KNOWLEDGE_STORE`: the zero-config `wiki` backend writes Markdown under `~/.hermes/knowledge-factory/`, and the optional `external` backend writes to a repository with `pages/`, commits, and runs a configurable sync CLI (`KF_STORE_SYNC_BIN`). Any other backend only has to implement the same protocol. No new embedders, no network in the turn, and fail-open if the plugin is unavailable.

## The problem, in operating numbers

An agent forgets between sessions. It isn't the model: knowledge lives in the conversation instead of a place the agent can consult. The cost shows up three times:

1. **Operator time**: correcting the same thing again and again.
2. **Quality**: when a fact is missing, the agent improvises — and an improvisation formatted as an answer is worse than a visible error.
3. **Latency**: stuffing more context into every turn to compensate is expensive forever.

## The thesis

> It's not a model problem. It's a knowledge problem.

Knowledge has three shapes — procedural, domain, and data-access — and a factory has three moving parts: **flag**, **curator**, **store**. What almost nobody has is the circuit that connects them.

## How it works (one line)

The agent raises a hand when something was missing → a nightly curator turns that flag into a knowledge page or a skill section → tomorrow the agent finds it.

## Why a buyer who knows the space cares

| Pain | What they buy |
|---|---|
| "It remembers nothing between sessions" | persistent knowledge, in the format the agent reads |
| "I explain the same thing every week" | the correction is applied **once**, overnight, with a source |
| "RAG returns nothing because the document doesn't exist" | the gap is recorded as a flag, not as silence |
| "Putting everything in context costs money and latency" | a flag is one append; the cost happens at night |
| "The agent makes things up" | every curation item requires a source and changelog; audited for contradictions |

## Architecture

```
agent ──flag_knowledge──▶ flags (JSONL, local, no network)
                                  │
                       nightly curator (cron)
                                  │
                 ┌────────────────┴────────────────┐
                 ▼                                 ▼
         knowledge pages                   skill sections
                 └──────── agent reads them tomorrow ────────┘
```

## Engineering guarantees (verified, not promised)

- **Zero keys and zero network**: the tool only appends to a local file.
- **Zero turn latency**: all intelligence runs overnight.
- **Deduplication**: one flag per gap, configurable cap per session.
- **Traceability**: every plan item carries a source; every closure records reason and destination.
- **Fail-open**: if the plugin fails, the agent is unaffected.
- **Plugin contract respected**: manifest with `provides_tools`, declared variables, `requires_hermes`, and the official gate (`hermes plugins validate` → passed).

## What it is NOT

- Not another memory engine: it does not replace active memory or a semantic store — **it feeds them**.
- Not RAG: it does not retrieve documents, it records **absences of knowledge**.
- Not magical self-learning: the curator writes with a source and changelog, and can be rejected.

## Commercial fit

- **For one-person teams** (the common case): stop being the only person who knows and the only one who corrects.
- **For agencies**: each client's knowledge lives separately and auditable.
- **For the marketplace**: zero configuration, zero keys, one-step installation; the value shows in the first week because users see their own corrections become knowledge.

## Roadmap

1. **Today**: flag + plan + resolve, validated plugin.
2. **Next**: nightly cron connected, with changelog and contradiction audit.
3. **Later**: enrich the curator with observations (not just flags) and publish to the marketplace.

## Risks, in writing

- Two memory layers can drift → explicit rule: ephemeral facts stay in active memory, durable ones move to the curated store.
- A curator with write permission can introduce errors that look canonical → mandatory source + contradiction audit.
- Flag noise → deduplication and a per-session cap.
