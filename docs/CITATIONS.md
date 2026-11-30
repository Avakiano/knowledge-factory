# CITATIONS.md — Source verification

Project: Knowledge Factory (Harrison Chase / LangChain), as implemented by this plugin.

## Classification rule

- **Verified in source**: the datum was checked by reading the full source at the URL indicated.
- **Inferred**: our own reasoning from verified sources; not written in any source.

## Verified sources

### F1 — Harrison Chase's original article (primary source)
- URL: https://www.langchain.com/blog/knowledge-factory
- Title: "How to build a knowledge factory" (Harrison's In the Loop / Deep Agents).
- Status: **Verified** — full text extracted with web_extract on 2026-11-27.
- Alternative URL identifier: https://blog.langchain.com/knowledge-factory/ (redirect to the final domain).
- Claims (cross-checked verbatim):
  - The missing piece is not better models or just more context: it is better knowledge (intro).
  - Context vs. knowledge distinction ("Context is what an agent has available when doing a task"; "Knowledge is the reusable understanding…").
  - Three pieces of knowledge: Skills (procedures), Domain knowledge (people, products, competitors, ARR), Data access guidance (Snowflake/Databricks as foundation; do not duplicate the source of truth, only access instructions).
  - Three pieces of the factory: an agent flagging mechanism, a background curator agent at a fixed cadence with access to raw sources (Notion, Slack), traces and flags, and a knowledge store (skills in GitHub, Notion, OKF in LangSmith Context Hub, a graph in Neo4j).
  - The curator must exist because agents using the knowledge "would make it ungovernable and full of contradictions" if they maintained it themselves.
  - Complete revenue-report example: renamed BigQuery column detected and flagged; new header requested by the finance owner; that night the curator reads flag + trace and updates two skills.
  - Conclusion: "Start with one recurring workflow, inspect where agents struggle, and close that loop."
  - On standards: the industry converged on skills for procedural memory; for semantic memory "it's early" and the format should not be over-complicated (OKF mentioned as a candidate, not a current standard).
- Note: a Spanish-language narration of the article exists; it adds no technical content beyond the primary source.

### F2 — Links referenced within F1 (existence confirmed, not read in full)
The following URLs appear in the body of the verified article; the URL exists as a reference in the original text, although its full content was not extracted:

- URL: https://www.langchain.com/blog/context-engineering-for-agents — Reference in F1. **Reference verified in F1**; content not extracted.
- URL: https://www.langchain.com/blog/how-we-built-langchains-gtm-agent — Reference in F1 (internal GTM agent). Content not extracted.
- URL: https://www.langchain.com/blog/design-agent — Reference in F1 (content studio). Content not extracted.
- URL: https://www.langchain.com/langsmith/engine — Reference in F1 (LangSmith Engine). Content not extracted.
- URL: https://docs.langchain.com/langsmith/python/managed-deep-agents-schedules — Reference in F1 (curator cadences). Content not extracted.
- URL: https://docs.langchain.com/oss/python/deepagents/skills — Reference in F1 (skill format). Content not extracted.
- URL: https://github.com/open-knowledge-format/open-knowledge-format — Reference in F1 (OKF). Content not extracted.
- URL: https://www.langchain.com/blog/introducing-context-hub — Reference in F1 (Context Hub). Content not extracted.
- URL: https://www.langchain.com/blog/how-to-give-your-agent-memory — Reference in F1 (memory). Content not extracted.
- URL: https://www.langchain.com/blog/components-building-company-harness — Reference in F1 ("we've built this at LangChain"). Content not extracted.

### F3 — Stack capabilities
- Capabilities of stack parts (knowledge store, hooks, skills, cron): **inferred from public documentation**; not a cited external source.

## Verification method

Sources were verified by reading the primary article directly at its canonical URL (https://www.langchain.com/blog/knowledge-factory). No datum in the report depends on search-engine results.
