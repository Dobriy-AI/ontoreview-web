# Developing alongside upstream OntoReview

## Why a companion repository

Keep one implementation of ontology assessment. The original repository continues to own its engine and local UI. This repository adapts that engine to a hosted product. Its independent Git history is intentional.

Dependency updates bring engine improvements. Changes to upstream NiceGUI screens do not automatically appear in the hosted interface. Port those deliberately or extract useful components upstream when both applications can share them.

A fork is useful when preparing changes to the engine itself. Using a long-lived UI fork would instead make both applications edit the same NiceGUI files, global session model and configuration code. Each upstream UI change would then require reconciliation. The existing UI has process-global session state, so adding a login control alone would not make it multiuser.

Developing server mode inside the original repository is also reasonable if its maintainers want to own the hosted product and shared release process. The companion approach keeps that organisational commitment optional while allowing both products to share engine improvements immediately after a tested dependency update.

## Current boundary

`pyproject.toml` contains the authoritative full upstream commit. `uv.lock` records its resolved dependency graph. The adapter calls the upstream loader, extractor, rules and individual evaluators with an explicit `Config`, then uses the upstream JSON result builder. Calling evaluators individually lets the hosted service bound ROBOT execution time and remove import declarations only from its disposable input. Check implementations and report parsers remain upstream. The JSON builder is in `cli_evaluate`, so compatibility tests protect an integration seam that may change. A small public engine result API is a suitable future upstream contribution.

The [interface map](interface-map.md) tracks the controls bound to upstream functions and remaining gaps. The quality adapter covers built-in rules, offline IRI checks, local OntoCheck metrics, ROBOT, HermiT and ELK. Its contract tests exercise actual findings, consistency and inconsistency, result shape and coverage, source hashing, unchanged input, ignored local configuration, disabled imports and malformed input. Python network access is disabled during tests. Kubernetes acceptance separately verifies container confinement, including native Java processes.

## Hosted engine 1.0.13

The [changes since 1.0.5](https://github.com/sensein/ontoreview/compare/840bc1c91d24a1c1940f4e8a944f695917d08bb2...f19835bb6d7fc5dfe8765cadced1ad60f090b6a3) include the switch from `OB` to `OR` rule identifiers. Saved results retain their original codes and engine version. Running current checks creates a separate assessment using the saved input.

The image unpacks the pinned vocabulary database once under `ONTOREVIEW_BUNDLE_DIR`. The API reads this snapshot directly. Each assessment gets a disposable cache for the built-in reuse rule and IRI checks. Keep online reuse searches and Wikidata disabled so uploaded labels stay in the worker. On the example ontology, OR029 now identifies potential matches for Document and Report, bringing the example to eight distinct issues.

For rollout, test a guest assessment, a saved report and a term search in staging. Pause new submissions and drain existing jobs before switching revisions. Use the same engine revision for the API, dispatcher and worker image, then verify `/api/config` and a new assessment before reopening submissions. The dispatcher and worker both reject jobs queued for another engine revision. Follow the same sequence on rollback.

## Adopt an upstream improvement

1. Review the upstream change and choose its full commit SHA or resolve a release tag to a SHA.
2. Create a branch in this repository, for example `deps/ontoreview-<short-sha>`.
3. Update the dependency using the chosen SHA:

   ```sh
   uv add 'ontoreview @ git+https://github.com/sensein/ontoreview.git@FULL_COMMIT_SHA'
   uv run --locked pytest -q
   ```

4. Review both `pyproject.toml` and `uv.lock`, plus changed findings on representative fixtures. A passing schema test does not prove unchanged scientific results.
5. Open a pull request with the upstream comparison link, relevant behaviour changes and test results. Merge only after compatibility succeeds.
6. Once a hosted release exists, build an immutable worker image, validate it in staging and update its digest through the infrastructure repository. Rollback restores the previous image and configuration, not just a Git branch.

There is no automatic deployment or scheduled update in this repository. CI runs on push and pull request, and can be started manually. Later contracts should cover each newly exposed capability, especially repair source hashes, documentation outputs and evaluator settings.

## Where to make changes

| Change | Location |
| --- | --- |
| New quality rule, parser correction, repair algorithm or documentation output | Upstream OntoReview, followed by a dependency update here |
| Account menu, organisations, workspace access or upload interaction | This repository |
| Queue lifecycle, worker adapter, result presentation or artifact authorization | This repository |
| Domain, credentials, ingress, storage classes or cluster capacity | Infrastructure repository |

If an urgent engine fix cannot wait for upstream, use a clearly identified temporary fork commit in the dependency. Link the upstream contribution and replace that pin when merged. Avoid accumulating an untracked copy or monkey patches here.

Git dependencies and lock behaviour follow the [uv dependency documentation](https://docs.astral.sh/uv/concepts/projects/dependencies/).
