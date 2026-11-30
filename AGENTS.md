# AGENTS.md — minimum contribution protocol

1. **The repo is the source of truth.** Tests import `tools/`, `plugin/` and `__init__.py` from
   this checkout; never import live copies outside the checkout — those copies are synced only at deploy time.
2. **Green before committing.** Run, from the repo root:

   ```bash
   python -m unittest discover -s tests -v
   hermes plugins validate plugin
   ```

   CI uses an ubuntu + macOS + Windows matrix (Python 3.11) with `KF_SKILLS_DIR`, `KF_RUNS_DIR`,
   `KF_RECIPES_DIR`, `KF_EXTERNAL_STORE_DIR`, `KF_STORE_SYNC_BIN` and `KF_FLAGS_DIR` pointing to `.ci/`. There is no real
   external store or sync CLI: the workflow creates test skills and a sync stub.
3. **Repo↔live dedup is opt-in.** Tests comparing against deployed copies are skipped
   unless `KF_TEST_LIVE_DEDUP=1`. Never enable it in CI.
4. **Plugin changes:** if you touch `plugin.yaml`, `__init__.py` or `plugin/__init__.py`,
   keep the three repo copies (`__init__.py`, `plugin/__init__.py`, `plugin/plugin.yaml`)
   equivalent and update the README. The deployable copy's `README.md` is synced
   separately, with a backup — do not edit it blind.
5. **Code rules:** do not change `tools/recipe_tool.py` or `tools/curator.py` "just because":
   only with a test that demonstrates the failure. No network, no credentials, and no writes to
   the real knowledge store from the suite (always tempdirs).
6. **Commits and push:** short imperative messages with the touched area (`fix(kf):`,
   `test(kf):`, `docs(kf):`). Push to `master` only with green CI; if the workflow does not
   trigger, use an empty commit push (`--allow-empty`) and verify with
   `gh run watch` / `gh run list`.
