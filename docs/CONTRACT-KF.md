# knowledge-factory contract — what it owns, what it writes, and how it runs

Status: **contract draft**, written before the definitive repository was defined.
Reason: there were wired pieces (flag -> curator -> page or SKILL.md -> hook) but **no written
contract**. Without a contract, every wiring decision is re-argued when the repo is created and then lost.

---

## 1. The gap this contract fills

A skill catalog is not a plan. The catalog answers *what exists*; the plan answers *what gets done,
in what order, with what evidence that it went well*.

Observed in a large agent stack:

| Part | What it contributes | What it does NOT contribute |
|---|---|---|
| Thousands of `SKILL.md` files | procedural knowledge, loadable | **order between skills** |
| Knowledge store (thousands of pages) | domain knowledge, searchable | order between skills |
| Active memory (many entries) | per-turn context | order between skills |
| Passive memory | passive session capture | order between skills |

The Agent Skills format **defines no sequence or dependency field** (verified at
agentskills.io/skill.md: only `name`, `description`, `license`, `compatibility`, `metadata`,
`allowed-tools`). The MCP protocol does not either. Ordering is delegated to the client.

**A sandbox-equipped stack solved it with code mode**: the agent emits code that composes catalog
calls inside a sandbox. The code is the plan, executable and reproducible.
**Hermes has no code-mode sandbox**, so today the LLM decides the order each turn: probabilistic,
not testable turn by turn.

**Design consequence:** sequencing does not require code mode. It requires a **stored plan
artifact**. Code is one implementation of that artifact; a declarative recipe is another.

---

## 2. What knowledge-factory owns

| Responsibility | Today | Contract |
|---|---|---|
| Record missing-knowledge flags | yes (`flag_knowledge`) | yes |
| Inject at the start of the turn | yes (`pre_llm_call` hook) | yes, with a token ceiling |
| Curate: flag -> destination | yes (runs nightly) | yes |
| Write into an existing skill (procedural) | yes | yes, with an anti-sprawl lock |
| Write a page in the store (domain) | yes | yes |
| **Emit and execute RECIPES (skill order)** | **no** | **yes — central piece** |
| Create new skills | no (on purpose) | no: patch only; a human decides creation |
| **Report skills that do not earn their place in the index** | no | yes — `skills_audit --inventario`: detect and flag only |

---

## 3. Data contracts

### 3.1 Flag (`flags/<month>.jsonl`, one JSON line per flag)
```
{ "ts", "deficit", "tried", "suggest", "agent", "source", "kind", "status" }
```
`kind` in {gap, stale, wrong, missing_access, surplus}. `status` in {open, resolved}.

`surplus` is **additive**: it does not change the field set, the record shape or the meaning
of the original four, so an existing producer or consumer of flags keeps working unchanged.

| kind | Meaning | Raised by |
|---|---|---|
| `gap` | the knowledge did not exist | agent, while working |
| `stale` | it exists but is out of date | agent; `skills_audit` (duplicate lessons) |
| `wrong` | it exists and is incorrect | agent |
| `missing_access` | the source exists but is not reachable | agent |
| `surplus` | **it exists and should stop occupying the index** | `skills_audit --inventario` |

### 3.2 Recipe (`recipes/<name>.yaml`) — THE MISSING ARTIFACT
```
name: <slug>
trigger:            # when it applies (deterministic, no LLM)
  keywords: [...]
  lane: default | worker
  min_matches: 2
techo_tokens: 1200  # maximum budget this recipe may add to the turn
pasos:
  - id: 1
    skill: <name-of-existing-skill>
    hace: <verb> <object>          # "hace" is the canonical schema key
    entrada: [...]
    evidencia: <file/output proving the step ran>
    gate: <measurable boolean condition>   # on failure the recipe stops and raises a flag
cierre:
  flag_on_failure: true
  escribe_en: skill | store
```
Rule: **every step cites a skill that already exists**. A recipe that invents steps without a skill
is an unsupported plan: it is rejected at validation.

Legacy key: `cierre.bandera_si_falla` is read silently as an alias of
`cierre.flag_on_failure` (backward compatibility; no output or behavior change).

### 3.3 Injection log (`inyecciones-<month>.jsonl`)
The equivalent of a sandbox-equipped stack's reasoning log: what was injected, how much, on which
lane, and for what reason.

### 3.4 Single UNIFIED flag-closure contract
ALL closures (nightly curator, `knowledge_resolve` tool, `flag_knowledge --resolve` CLI)
write EXACTLY the same set of fields over the `status: "open"` record:

```json
{ "status": "resolved",
  "resolved_at": "<local ISO, timespec seconds>",              // canonical
  "resolved_by": "<'curator' | 'cli' | <agent>>",              // canonical
  "resolution": "<reason / what was done>",                    // canonical
  "resolution_target": "<'skill: <dir>' | 'page: <file>' | ''>", // canonical
  "resolved_ts": "<== resolved_at (compatibility alias)>",
  "resolved_destino": "<== resolution_target (compatibility alias)>" }
```

Closure rules:
1. **Destination** = basename of where the knowledge landed: `skill: <directory>` if a SKILL.md
   was patched, `page: <file>.md` if it went to the store.
2. **The curator closes ONLY if publication succeeded**: the page route requires `git commit`
   rc=0 **and** store sync rc=0; the skill route requires that the SKILL.md write did not fail.
   If it failed, the flag stays `open` and the `apply_plan` result includes
   `resuelta: false` plus a `cierre` field with the cause.
3. **`knowledge_resolve` validates the `ts`**: if none of the requested timestamps corresponds to
   an open flag, it answers `success: false` with details (previously a false positive
   `success: true, resolved: 0`).
4. **History preservation**: the `knowledge_resolve` rewriter reads ALL lines of the monthly file
   (open and resolved), updates only the requested ones, and rewrites that file with `.tmp` +
   `os.replace` (atomic). The ledger and injection logs are never rewritten.
5. **Deterministic skill routing**: build_plan emits `action: "skill"` when
   (a) `suggest` starts with `skill: <name>`, or (b) `kind` is `stale`/`procedural`.
   A `skill: <name>` resolves by exact folder name; `_find_skill`'s fuzzy match remains a fallback.


### 3.5 Inventory audit (`skills_audit --inventario`) — `kind: surplus`

The method asks for knowledge that is **exact, not repeated and well ordered**. Two of the three
have a piece attached: flags for what is wrong or missing (section 3.1) and duplicate-line
detection for what is repeated (`skills_audit` mode 1). The third had none — nothing measured
whether a skill earns the space it takes in the index, and that space is paid on every turn by
every call.

The inventory closes that gap **without adding a writer**:

```bash
python tools/skills_audit.py --inventario            # report only (exit 0)
python tools/skills_audit.py --inventario --flag     # also raises kind=surplus flags
python tools/skills_audit.py --inventario --json     # machine-readable report
```

What it does, in order:

1. Reads `<skills dir>/.usage.json` (Hermes telemetry keyed by skill: `use_count`, `view_count`,
   `last_used_at`, `state`, `pinned`).
2. Cross-checks it against the `SKILL.md` files that actually exist under `KF_SKILLS_DIR`.
3. A skill is a **candidate** only if all of these hold: it exists on disk, it is not under
   `.archive/`, `use_count == 0` **and** `last_used_at` is empty (no record at all counts as zero,
   because nothing was recorded), it is not `pinned: true`, it is not `state: archived`, and its
   name appears neither in `skills.disabled` nor in any `skills.platform_disabled.<platform>`
   bucket of the Hermes config.
4. With `--flag`, one flag per candidate is written through `flag_knowledge.add` with
   `kind: surplus` and `suggest: archive: <name> - ...`. An open surplus flag is never raised a
   second time (the writer is the same function the CLI uses; there is no second copy of the
   write path).

Rules:

- **Read-only over the skill tree.** The audit never edits, moves or archives a `SKILL.md`: it
  detects and raises flags. Whether a candidate is archived (`.archive/`) or kept is a decision
  for the curator or a human, and this repository provides no command that executes it.
- **The plan never publishes a surplus item.** `build_plan` emits `action: "revisar"` with
  `requiere_changelog: false`; `apply_plan` skips the item and leaves the flag `open`. Auto-
  publishing it would create one store page per never-used skill, and closing it without a write
  would claim a publish that never happened (rule 2 of section 3.4).
- **Fail open.** A missing `.usage.json` (fresh install), a corrupt one, a missing skills
  directory or an unreadable config all degrade to `reason: no usage telemetry available ...`, no
  candidates, no flags, exit code 0. Data problems must never look like crashes, and must never
  produce flags based on nothing.
- **Every path is injected.** The skills tree comes from `KF_SKILLS_DIR`; the disabled lists come
  from `KF_HERMES_CONFIG` (then `HERMES_CONFIG`, `HERMES_CONFIG_PATH`, `$HERMES_HOME/config.yaml`,
  finally `~/.hermes/config.yaml`). Defaults exist only as an uninhabited fallback, never as the
  only option.
- **Ordering of precedence is a contract, not an implementation detail**: the audit must read the
  same config the platform writes, otherwise a skill already excluded by configuration would be
  reported as surplus by the piece that is supposed to detect what nobody excluded.


---

## 4. Cycle (what runs, in order)

```
1. SESSION START   pre_llm_call hook -> lane rule + open flags + candidate recipe
2. TURN            the agent works; if knowledge is missing -> flag
3. TURN END        what worked / what didn't -> flag on failure, or recipe step completed
4. NIGHT (runs nightly)  curator: flag -> existing SKILL.md or page in the store + sync
5. MONTHLY         recipe reviewer: a recipe whose steps keep failing is rewritten
```

Deterministic points (independent of the LLM): recipe trigger, step order, gates, and curation
destination. The only probabilistic part is step execution.

---

## 5. Acceptance criteria (measurable, not narrative)

| # | Criterion | Measurement |
|---|---|---|
| 1 | A flag reaches the right destination | `knowledge_flags` -> file in `pages/` or a new line in the cited SKILL.md |
| 2 | Curated knowledge is retrievable | read and search the store for the slug |
| 3 | Injection leaves a record | one line per turn in `inyecciones-<month>.jsonl` |
| 4 | A procedural flag patches a skill, does not create one | the SKILL.md count does not rise |
| 5 | The recipe fires by trigger, not by judgment | same turn text -> same recipe chosen |
| 6 | The ceiling is respected | injected bytes < recipe ceiling + fixed rule |
| 7 | The inventory never writes to the skill tree | `SKILL.md` count and content hash are identical before and after a `--inventario` run |
| 8 | No telemetry means no flags | `--inventario --flag` on an installation without `.usage.json` exits 0 with zero flags |

---

## 6. Out of scope (explicit, so it does not get reopened)

- **Automatically creating skills**: anti-inflation lock. The curator patches; a human decides creation.
- **Archiving, deleting or editing a skill to retire it**: the inventory stops at the
  `kind: surplus` flag. Moving a skill to `.archive/` is a decision for the curator or a human,
  and this repository ships no command that executes it.
- **A third store**: no additional storage is added. Active memory injects, passive memory archives,
  the librarian store preserves.
- **Replacing active memory**: its entries are the most valuable asset; no new piece competes with them.
- **Depending on code mode**: the declarative recipe must run without a sandbox. If a sandbox ever
  exists (Hermes or another sandboxed stack), the recipe is what the code would execute.

---

## 7. Actual status

Wired and tested: flags, hook with logging, curator with skill routing, nightly cron,
flag -> page -> store sync -> search circuit.
**Not built yet: the recipe and its executor.** That is the piece that turns the catalog into a plan.

Also wired and tested: the inventory audit (`skills_audit --inventario` -> `kind: surplus` flags)
and its no-op handling in the plan. It detects; neither the tool nor the curator archives a skill.

---

## 8. Why declarative recipes instead of code mode

Cloudflare's *Code Mode: the better way to use MCP* (2025-09-26,
https://blog.cloudflare.com/code-mode/) is prior art for using a generated program as the plan: an
agent composes catalog calls in code, and the sandbox executes that code as an auditable artifact.
Knowledge Factory takes the same motivation but keeps the artifact declarative: a YAML recipe is
the portable, diffable and human-reviewable representation of the same sequencing need, and it runs
without a sandbox (Starlark in Go is the closest comparable implementation; we do not depend on it).
if a sandboxed code-mode stack is available, the recipe is the portable intermediate representation; the executor compiles to it

## 9. The gatekeeper: the recipe is validated BEFORE execution

In a sandboxed stack, Starlark is the final gatekeeper: it receives what the model proposed,
checks that the requirements are present, and only then decides how to assemble and execute it.
The phase separation is the same one already documented in the sandbox guide: **compilation errors
are re-injected for repair; execution errors are audited and aborted.**

The recipe gatekeeper implements that validation phase (`tools/recipe_tool.py`):

```bash
python tools/recipe_tool.py recipes/demo-cycle.yaml
# VALIDATED | steps: 2

python tools/recipe_tool.py recipes/broken-recipe.yaml
# REJECTED | steps: 2
#   ERROR  step 1: missing 'evidencia'
#   ERROR  step 1: skill 'skil-que-no-existe' does not exist
#   warning  techo_tokens=2500 is high: the memory layer already injects tokens per turn
```

What it checks, in this order:

| # | Check | On failure |
|---|---|---|
| 1 | The recipe exists and is valid YAML | abort before reading steps |
| 2 | Required recipe fields (`name`, `trigger`, `pasos`, `techo_tokens`) | error naming the field |
| 3 | Every step declares `id`, `skill`, `hace`, `evidencia`, `gate` | per-step error, not generic |
| 4 | **The cited skill exists in the index** | error with up to 3 similar names |
| 5 | The ceiling is numeric, positive and reasonable | error or warning as appropriate |

**The rule the gatekeeper enforces:** a recipe cannot cite a step without a backing skill.
It is the equivalent of Starlark's `undefined: name` — the error says exactly what is missing, so
the proposer can repair the recipe without guessing.

---

## 10. Where the tokens the recipe must save come from

Verified in Anthropic, *Code execution with MCP: Building more efficient agents* (2025-11-04,
https://www.anthropic.com/engineering/code-execution-with-mcp):

> *"This reduces the token usage from **150,000 tokens to 2,000 tokens** — a time and cost saving
> of **98.7%**."*

Important caveat about that number: **the 98.7% measures the load of tool DEFINITIONS**
(reading the whole catalog at once vs. discovering it on demand), not chaining.

The chaining saving is different, and the article separates it:

> *"Every intermediate result must pass through the model... For a 2-hour sales meeting, that could
> mean processing an additional **50,000 tokens**."*

### Our reality, measured

| Cost source | Where we are today |
|---|---|
| Tool definitions | **mitigated**: a deferred catalog exposes tools "on demand"; context loads only the base ones |
| Chained intermediate results | **mitigated by the recipe executor**: a program chains steps and returns only the tail; **not mitigated in the conversational turn** |
| Per-turn injection | **our largest cost**: memory injection plus the rule |

**Design conclusion:** the recipe executor must be a program, not a chat loop.
That already solves the problem without being called code mode: it is a program that composes
steps and returns only the final result.

### Law 6 (new, most profitable): intermediates do NOT enter the context

A recipe step runs inside the process. Its raw output **does not** get injected into the model;
only this comes back to the model:

- the `evidencia` (artifact path or minimal structure), and
- the `gate` verdict (pass / no pass).

If a step needs to pass data to another, it passes **by file**, not through the context. That is
exactly the difference between "every tool call feeds the neural network to copy itself into the
next one" and "code skips that step".
