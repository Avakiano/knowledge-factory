# knowledge-factory — step-by-step usage guide

The plugin turns today's work into knowledge for tomorrow. It has four parts:
a gatekeeper that validates, a recipe executor, a flag store, and a nightly curator.

## 0. Check that the plugin is healthy

```bash
hermes plugins validate .
hermes plugins list | grep knowledge-factory
```

Expected: `Validation passed` and the plugin in the enabled list.

## 1. Raise a flag (the agent signals that knowledge was missing)

```bash
python tools/flag_knowledge.py \
  --deficit "No way to restart the overlay after a reboot" \
  --tried "relaunched the process without checking the port" \
  --suggest "check the port before relaunching" \
  --agent default --kind gap
```

Check its status:

```bash
python tools/flag_knowledge.py --list
```

## 2. See the curator's plan (writes nothing)

```bash
python tools/curator.py --plan
```

It returns, for each flag, the destination and the action. That is the routing decision, auditable.

If the configured sink does not exist, the run stops right here (exit != 0) and names
the path and the environment variable to fix (`KF_KNOWLEDGE_BACKEND` /
`KF_KNOWLEDGE_STORE`) as its first lines, instead of emitting items it cannot publish:

```text
ERROR sumidero de conocimiento invalido: no existe .../external-store/pages (raiz del store externo gbrain) | arregla KF_KNOWLEDGE_STORE o KF_EXTERNAL_STORE_DIR hacia un checkout con pages/
Plan detenido en fase plan: 0 items emitidos, 0 banderas tocadas. Configura KF_KNOWLEDGE_BACKEND / KF_KNOWLEDGE_STORE y vuelve a correr.
```

## 3. Apply curation

```bash
python tools/curator.py --apply --dry-run   # what it would do
python tools/curator.py --apply             # actually do it
```

Routing: if the flag is procedural and a matching skill exists, **patch the SKILL.md**.
Otherwise, write a page to the configured store and sync. It never creates new skills.

## 4. Write a recipe (the ordered plan)

A recipe says what gets done, in what order, with what evidence, and which gate approves it.

```yaml
name: demo-cycle
trigger:
  keywords: [issue, pr, merge]
  lane: default
  min_matches: 2
techo_tokens: 900
pasos:
- id: 1
  skill: opencode
  hace: run the agent on the ticket     # canonical schema key; value translated
  cmd: your-agent-cli --issue 43
  evidencia: .factory/agent.log
  gate: contiene:DONE                   # gate name is a literal: "contains"
  timeout_s: 600
- id: 2
  skill: code-review
  hace: review the diff against the brief
  cmd: your-review-cli
  evidencia: .factory/review.txt
  gate: contiene:LGTM
```

## 5. Go through the gatekeeper (it executes nothing)

```bash
python tools/recipe_tool.py recipes/demo-cycle.yaml
```

If something is missing it says so precisely:

```text
REJECTED | steps: 2
  ERROR  step 1: missing 'evidencia'
  ERROR  step 1: skill 'skil-que-no-existe' does not exist
```

Rule: a recipe cannot cite a step without a skill backing it in the index.

## 6. Execute

```bash
python tools/recipe_tool.py recipes/demo-cycle.yaml --run --dry-run  # plan
python tools/recipe_tool.py recipes/demo-cycle.yaml --run            # execute
```

Output (law 6: a step's raw output does NOT enter the context, only its evidence):

```text
OK execution
  step 1   opencode          ok      42.1s  evidencia=.../step-1.log
  step 2   code-review       ok       8.3s  evidencia=.../step-2.log
  log: .../registro.json
```

If a gate fails, the recipe **stops at that step** and does not execute the following ones.

## 7. Available gates

| Gate | Meaning |
|---|---|
| `rc=0` | the command exited successfully |
| `contiene:TEXT` | the output contains the text (`contiene` is the gate's literal name) |
| `regex:PATTERN` | the output matches the pattern |
| `existe:PATH` | the file exists after the step |

An unknown gate is reported as `gate-no-evaluable` and is **not** assumed to have passed.

## 8. Where everything lands

| What | Where |
|---|---|
| Flags | `$KF_STORE_DIR/<month>.jsonl` |
| Per-turn injection log | `.../flags/inyecciones-<month>.jsonl` |
| Domain knowledge | `$KF_KNOWLEDGE_STORE/pages/` |
| Procedural knowledge | `$KF_SKILLS_DIR/**/SKILL.md` |
| Recipe runs | `$KF_RUNS_DIR/<recipe>-<ts>/` |

## 9. What runs on its own

| Cron | When | What it does |
|---|---|---|
| `knowledge-curator` | runs nightly | plan + apply curation |
| (optional) a watchdog of your choice | as configured | keeps your own integrations alive |

## 10. How it relates to the other layers

| Layer | Role | Does not do |
|---|---|---|
| Active memory | injects each turn | does not curate or write skills |
| Passive memory | archives sessions | does not inject into the turn |
| Knowledge store | librarian, canonical store | does not decide any ordering |
| **knowledge-factory** | the circuit: flag -> curation -> skill/page -> recipe | does not run the agent's turn |
