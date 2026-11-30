# Knowledge Factory — method report (based on Harrison Chase / LangChain)

A public summary of the method and how this plugin implements it.
Primary source: https://www.langchain.com/blog/knowledge-factory. Detailed citations in `CITATIONS.md` in the same directory.

---

## 1. The method extracted from the video [verified in source]

### 1.1 Central thesis
What is missing for AI to work inside an organization is not better models or "just more context": it is better knowledge — how the company works, what standards it applies when operating, where the data lives and how it is accessed. That know-how is mostly tacit, implicit and scattered (in the heads of the most effective staff and in incomplete documents). Knowledge is not written once: it is manufactured by a continuous system that gathers, cares for and maintains it. (F1, intro and "Context vs knowledge".)

### 1.2 Conceptual distinction: context vs. knowledge
- **Context**: everything the agent has at hand during a task (user message, open files, tool results). It is ephemeral.
- **Knowledge**: reusable understanding that persists so the task is done well (what a metric means, which source to trust, how a specific case is handled). It is persistent and curated. Sometimes it is written down; often it is not.
- Knowledge becomes context in future work, but it must not be the agent's only context: data already reliably stored (BigQuery, Salesforce) is delivered as-is, without passing through the factory. (F1.)

### 1.3 What is manufactured: three pieces of knowledge

| Piece | What it is | Decays | Example from the article |
|---|---|---|---|
| Skills | Procedures, instructions and scripts for doing the work the organization's way. Many were never written down: they were passed from one colleague to another. | Medium | How to prepare a report in the LangChain style (GitHub, standard skill format) |
| Domain knowledge | Core facts: people, products, competitors, policies, definitions (e.g., how ARR is calculated). | Low | ARR calculation method in the corporate wiki |
| Data access guidance | Which data lives where and how to query it. Do not duplicate the existing source of truth (Snowflake/Databricks): only keep clear instructions. | High | How to access numbers in BigQuery/Salesforce (stored as skills in Context Hub) |

The problem each solves: skills eliminate person-to-person tacit transmission; domain knowledge corrects "written but incomplete or wrong" (a consequence of volume); access guidance frees the agent from rediscovering on every run where the information lives.

### 1.4 How it is manufactured: three pieces of the factory
1. **Flagging mechanism.** Agents mark, while working, which knowledge is missing or wrong. They are given a tool: at minimum report the problem and, optionally, propose the correction. The agent does not rewrite knowledge on its own: it records the problem and its proposal and continues its task. Each signal is "a flag planted exactly where the gap is".
   - *Problem it solves*: let the work itself reveal what is missing, instead of documenting in anticipation.
2. **Background curator agent.** Runs on a fixed cadence (e.g., every night) and needs three accesses: to raw sources (Notion, Slack) where knowledge is scattered; to agent traces, to see how people try to use them and turn that into skills; and to the raised flags. It updates, organizes and maintains the store.
   - *Why a separate agent*: keeping it by hand is "a Herculean effort"; working agents, pursuing their own goals, must not maintain the knowledge they use — according to Chase, it would become ungovernable and full of contradictions. Fixing it well requires deep understanding of the underlying knowledge and the other sources.
   - *Problem it solves*: continuous operation without a human holding it together, and a single coherent write signature.
3. **Knowledge store.** In a sense "the least important part": it can be skills in GitHub, a single Notion file, OKF inside Context Hub, or a knowledge graph in Neo4j; the curator must know how to interact with all those formats. In another sense it is the least explored area: the industry has converged on skills for procedural memory; for semantic memory another standard will probably emerge (perhaps OKF). "It's early": better not to over-complicate the format.

### 1.5 Closed loop (end-to-end example from the article)
Agent prepares a revenue report → uses raw data directly (BigQuery/Salesforce) + a writing skill (GitHub) + durable ARR knowledge (wiki) + access guidance (Context Hub) → notices someone renamed a BigQuery column, resolves it on the fly and raises a flag with the proposed name → the finance owner corrects the format alongside the agent and asks for a new mandatory header (recorded in the trace) → that night the curator reads the flag and the traces and updates two skills (use the new column; include the header) → the next report is born with both learned improvements.

### 1.6 How to start
Three steps: pick ONE repetitive workflow, observe where agents struggle, close the loop. The goal is not to document everything before agents start, but to build a system where doing the work reveals what is missing and closing those gaps improves what comes next. LangChain already operates this in its internal agents (GTM, content studio) and in LangSmith Engine, which keeps a factory per monitored agent; it is helping customers bring it to theirs.

---

## 2. Comparative map against a typical agent stack [inferred except where noted]

| Chase piece | A typical agent stack | Verdict | Reason |
|---|---|---|---|
| Knowledge store | **Knowledge store** (Markdown pages with slugs, embeddings and MCP access) | **Reuse** | Already fulfills the canonical-store role: persistent, queryable by agents via MCP, editable by a curator. Chase himself warns the format is the least important part: do not wait for OKF or migrate to anything. |
| Knowledge injected as context each turn | **Active memory** (pre_llm_call hook, reranker, tenant/profile scope) | **Reuse with a limit** | Covers delivery of knowledge in the turn. Limit: it is short-cycle active memory (low confidence), not a canonical body of operational truth; the factory needs a canonical area to write to. Per-turn injection has a real cost: do not grow it naively. |
| Skills | **Hermes skills** (SKILL.md + references/, on-demand loading with skill_view) | **Reuse as-is** | Exactly matches the standard on which "the industry has converged in skills for procedural memory" (verbatim from F1). Conversion work: zero. |
| Curator's raw sources | Configurable local repos, mail (himalaya), existing collection/ingestion cron jobs | **Reuse** | The inputs already exist; the curator feeds on the same flows. |
| Agent traces for the curator | Hermes session logs and the agent stack (issue→PR→merge pipeline with measurable gates) | **Adapt** | Chase uses LangSmith traces; there is no centralized trace UI here, but there are session logs and the stack's pipeline (PRs, reviews and conflicts are a rich "where it got stuck" signal). Adapt = define which log segments to read and where the curator queries them. |
| Flagging ("raising a hand") | **Does not exist** | **Build** | Missing piece number one and the cheapest in the project: a small MCP tool (`flag_knowledge`) writing structured flags to disk, plus an instruction in the prompt/skill to use it when a knowledge search fails. |
| Curator agent | Hermes cron + a dedicated agent | **Build** | The infrastructure (cron) already exists; use a pinned model version where applicable. What is missing is the curator harness: prompt, write permissions to store and skills, and nightly cadence (method requirement: in the background, never in the working agent's turn). |
| Data access guidance | Scattered source indexes in skills/store | **Adapt** | Our "source of truth" is heterogeneous (repos, web, mail, caches). It materializes as small skills for "how to query each source", with no new central schema. |
| Snowflake/Databricks as data foundation | — | **Drop for now** | No corporate warehouse is operated here; F1's "data foundation" claim has no useful counterpart in this stack today. |
| Neo4j graph / OKF as store | — | **Drop** | Chase lists them as equivalent alternatives and warns there is no mature standard for semantic memory. Adding a new engine would duplicate maintenance without closing any gap. |
| Factory per agent (LangSmith Engine pattern) | — | **Defer** | Viable only after factory nº 1 is operating; before that it is premature investment. |

---

## 3. Phase-by-phase implementation plan

### Phase 0 — Store audit (half a day)
- Classify existing knowledge in the store: which pages are domain, which function as skills, and which active-memory entries represent durable facts deserving promotion to the store.
- **Measurable success criterion**: at least 80% of store pages classified into the three pieces (skills / domain / data access).

### Phase 1 — Minimum viable circuit (1–2 work sessions)
1. Flagging tool: structured flags in the configured store (e.g., `flags/`), with minimal fields: which query failed, what was tried, suggestion if any.
2. Usage instruction in the system prompt / hook: agents consult first and, if knowledge is missing or wrong, raise a flag before improvising.
3. Nightly curator v1: a cron job reading flags + a batch of the day's traces, applying changes to store pages and skills, with a mandatory changelog per page (source: flag or trace).
- **Measurable success criterion**: in a real recurring flow (e.g., the weekly research already running on cron), within 2 weeks: at least 5 real flags, at least 60% resolved by the curator in the store, and 0 contradictions introduced (audit with the store's contradiction control).

### Phase 2 — Curator with traces (one additional week)
- The curator also reads repeated manual corrections (the article's "back and forth with finance" equivalent) and crystallizes them into skills.
- **Measurable success criterion**: at least 2 new or updated skills derived from real work in a month, and a correction applied once does not recur in later tasks (today's correction present in tomorrow's skill).

### Phase 3 — Scale to more flows / per agent
- Only if phases 1–2 are stable: a second factory per monitored agent (another agent stack) with the same pattern.
- **Measurable success criterion**: decreasing manual curation work month over month (the signal the method pursues).

---

## 4. Risks and what NOT to copy

Risks:
- **R1 — Two memories compete.** The canonical store and active (ephemeral) memory can diverge. Mitigation: explicit flow rule — ephemeral facts stay in active memory; durable ones go from curator to store; the curator never writes to active memory.
- **R2 — Curator hallucinating corrections.** A curator with write power can introduce false "knowledge" with a canonical appearance. Mitigation: mandatory changelog with source citation per edit; store contradiction control after each pass.
- **R3 — Per-turn latency.** Per-turn injection has a measurable cost. Mitigation: factory cost is concentrated in the nightly curator; raising turn cost "to put more knowledge in context" is forbidden.
- **R4 — Flag noise.** Enthusiastic agents may raise trivial or duplicate flags. Mitigation: per-session flag cap, deduplication in the curator, and no flag when the correction was already resolved manually on the spot.

What is not worth copying:
- **Knowledge graph (Neo4j) or OKF as a new store.** Chase himself lists them as equivalent and notes there is no standard yet for semantic memory; adding a new engine duplicates maintenance with no gain.
- **Documenting everything before starting** (an anti-pattern the method explicitly mentions). Documenting in anticipation kills the flag signal.
- **A data warehouse (Snowflake/Databricks)** — does not apply to this data inventory.
- **A factory per agent from day 1** — over-engineering before validating a single one.

---

## 5. Verdict

**Implementable: yes, partly already assembled.** Three of the method's pieces exist and work (store = configurable knowledge store, procedural format = Hermes skills, source collection = existing cron). Two new builds are required — the flagging tool and the curator agent with nightly cadence — plus one adaptation (local traces as curator input). The main return is not a new system, but closing the existing circuit so today's work corrects tomorrow's knowledge, with cost concentrated in the nightly curator and without touching turn latency.

### Verification-level record by section
- §1 (method): green — verified in the primary article.
- §2 (mapping), §3 (plan), §4 (risks): yellow — inferred; no additional code or exact-interface inspection of the stack in this task.
- Per-turn injection cost: a real cost; do not grow it naively. Cron credential details: not part of this public report.

---

## 6. Release

The repository is published as a single-commit public tree with a green CI suite (95 tests).
Naming and release notes are summarized in `docs/CLOSURE.md`.
