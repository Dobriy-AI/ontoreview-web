# OntoReview interface coverage

This release uses [the original OntoReview 1.0.13 interface](https://github.com/sensein/ontoreview/blob/f19835bb6d7fc5dfe8765cadced1ad60f090b6a3/src/ontoreview/ui.py) as the reference. Its NiceGUI application uses a process-wide session and local paths. The browser needs separate workspace selection, authorization and isolated workers for each run. Updating the engine changes how a check runs. Each new screen or field still needs a browser control and a job contract.

The web service reads the upstream navigation, CSS and output labels from the pinned source. It gets the rule catalog from the upstream registry. [The contract tests](../tests/test_toolkit.py) flag changes to the set of output choices so that a future upgrade needs an explicit coverage review.

| Original action | Where to find it online | Implementation and limits |
| --- | --- | --- |
| Choose source | Build → Upload file or Use saved input | Turtle, RDF/XML including OWL ontologies serialized as RDF/XML, N-Triples, N3, JSON-LD with inline contexts and self-contained LinkML YAML. Select any file and confirm the format, including Turtle saved as .owl. ZIP archives up to 50 MiB and 2,000 entries open locally. Choose one supported file to upload, up to 10 MiB uncompressed. |
| RDF project | Build → ZIP → Review a project with local imports | Select a root ontology, local imports and optional competency questions. Inspect the selected files before upload. Reuse the saved project or recheck a revised ZIP. |
| Collection documentation | RDF project → Website | Enable the collection index for one website per ontology. Add up to four additional languages under Documentation. |
| Quality check only | Build → Quality check only | Built-in rules, ROBOT, HermiT or ELK, offline IRI checks and local OntoCheck metrics. Open a report to see scope and coverage. |
| Select rules | Build → Settings → Built-in rules | Change severity or turn a check off. Display filters on Quality issues are independent. |
| Review and repair | Quality issues → Review fixes | Upstream FixSession suggestions, required fields, options, triple previews, safe selection and manual review. Save a separate copy with a patch and a change record. Review up to 1,000 suggestions and apply up to 250 decisions per copy within 64 KiB. |
| Preview the impact of a fix | Quality issues → Review fixes → open a suggestion | Compare the built-in findings each proposed option would resolve and introduce alongside the statements it changes. Switching options requires a fresh acceptance. |
| Resume a review | Run history → Resume review | Save changed fields, options, selections, last edited finding and explicitly kept drafts to the server. Undo a selection without losing edits. Ignore once or remember a matching suggestion for the same reviewer, workspace and ontology. Show ignored → Restore reverses that choice. |
| AI drafts | Quality issues → Review fixes → AI drafts and definition refinement | Sign in to refine definitions or draft missing descriptions, definitions, domains or ranges. Preview the text, confirm sending it to OpenAI, then review and edit before saving. Only the value you accept goes into the normal repair flow. |
| Verify edits | Quality issues → Check revised copy | The immediate summary compares built-in findings. Rechecking saves the revised file as a separate input for a full run, comparison or later builds. The earlier assessment keeps its original counts. |
| Website | Build → Website | ZIP of the upstream static site. Select single or multi-page layout, optional standalone HTML and files for machine readers. |
| Publish a website | Website result or Run history → Publish to GitHub Pages | Connect a GitHub account and choose or create a dedicated public repository. Review the files, branch and URL, then confirm. The history includes the last reported state and links to the commit and live site. |
| Portable document | Build → Single HTML file | Self-contained HTML download. Generated HTML is always downloaded as an attachment. |
| Editable documentation | Build → Markdown or MyST / Sphinx | ZIP of the original exporter output. Sphinx project files are included for MyST. |
| Control documentation | Build → Documentation, Appearance and graph, Document sections | Language, metadata gate, sections, term index, font, colour, layout and VOWL or UML graph options. Documentation contains built-in checks. Download quality.html for the additional selected checks on the input. |
| Compare versions | Build → Compare versions or Compare | Choose two completed inputs. Download the upstream HTML and Markdown changelog or the JSON result. |
| Interoperability check | Build → Interoperability check or Interoperability | Compare a source with one to five local references. Choose alignment alone, cross-domain interoperability (CDI) or scientific interoperability (SI). |
| Optional network checks | Quality issues → External checks | Signed-in reviewers preview and approve OOPS!, live HTTPS ontology IRIs, OLS class and property searches, SPARQL queries or RDF dump availability individually. The last 20 outcomes are private to the reviewer. |
| Term database | Term database | Search bundled vocabularies and terms extracted from a completed input. The shared vocabulary snapshot is read-only. |
| Run history | Run history → Open report | Return to a result, download files or rebuild using its settings. Rerun a pre-upgrade input to obtain new capabilities. |
| Defaults | Settings → Save defaults | Saved in this browser. Per-run overrides stay with the result. No file contents or decisions go into browser preferences. |

## Remaining local workflows

- Custom themes, automatic configuration discovery, remote imports, LinkML project imports and competency question files with external data remain local workflows.
- Local AI models, custom provider configuration, and unattended drafting remain local features. Hosted drafts use the pinned prompts with the context available in the saved assessment.
- BioPortal, repository release metadata, non-HTTPS destinations, automatic redirects and arbitrary remote imports remain outside the hosted checks.
- Editing the term database, running plugins and executing local shell deployment scripts remain outside this release.

## Local projects

ZIPs open in the browser. The default still sends a single file. In project mode the browser sends a manifest and the raw bytes of the selected files to the upload endpoint with the project header. The server validates the byte counts, rejects unsafe or overlapping paths, and constructs a fresh uncompressed ZIP snapshot. The limit is 20 files and 10 MiB combined, including the manifest. The source hash identifies that snapshot. The root file hash is in the project details.

Use RDF files with matching extensions. The isolated worker maps each ontology IRI, version IRI, relative file reference and optional explicit alias to a selected file. It checks every import before passing the complete mapping to OntoReview. Cycles use the upstream loader’s visited set. Missing or ambiguous dependencies fail the assessment. Imported terms appear in the term index. External evaluators, comparisons and alignment use root files. Edits apply to the root and leave dependencies intact in the revised ZIP.

Choose one YAML, JSON, CSV, TSV, RQ or SPARQL question file of up to 128 KiB and 25 questions. The upstream evaluator uses the full local graph. Queries are restricted to ASK or SELECT without SERVICE, FROM or additional data files. Query matches and failures appear in the report. The website exporter supports the primary language and up to four more codes. A collection creates one website per selected RDF ontology plus an index. Use .rdf for RDF/XML collection files. Each member needs the required metadata unless that requirement is disabled.

The [project tests](../tests/test_projects.py) compare a separately configured upstream session and site to the hosted worker, including terms, findings, question answers and multilingual data. The [browser test](../scripts/projects.browser.test.mjs) uses a disposable loopback account with a local worker and a fresh session in LOCAL_TEST_SESSION.

## Fix impact previews

New assessments call the pinned upstream `FixSession.precheck([suggestion])` inside the offline worker. Each suggestion with concrete options is checked separately against the unchanged baseline, using the assessment’s built-in rule settings. Manual findings and free-text fields have no predetermined option to preview. The external evaluators are available when checking the revised copy.

A worker spends up to two seconds per suggestion and twelve seconds across the assessment. Preview data uses at most 1 MiB and yields space to the report and exports. A timeout, missing preview or failed check is marked unavailable. An empty list of findings means the check completed. Older reports can be reassessed with **Run current checks**. Selecting a different proposal saves an unapproved choice. Use **Accept** to include it in a revised copy. The engine rechecks the combined changes when writing the revision.

The [impact browser test](../scripts/impact.browser.test.mjs) uses a disposable loopback service with [impact.ttl](../tests/fixtures/impact.ttl). The [comparison tests](../tests/test_impact.py) check both alternatives for OR024 against upstream, including the effect of disabling OR013.

## Private review progress

Run migration 005 before rolling out the dispatcher, workers and API. GET and PUT on `/api/workspaces/{workspace_id}/jobs/{job_id}/review` check membership each time. Changes carry a version and matching fingerprints. In a conflict, keep the current tab open to copy unsaved text before explicitly loading the saved version. Up to 512 KiB of unfinished decisions can be stored per reviewer and run. The existing limit for one published change set still applies.

The client sends a review version for publication. The server revalidates the original input and rebuilds the approved changes from storage. Only successful publication of the revised file and any requested export clears that version. Guest progress transfers with the run at sign-in. Deleting the run removes its drafts. Future ignores store matching digests separately, using the ontology IRI or the exact file hash for anonymous inputs.

The [recovery browser test](../scripts/reviews.browser.test.mjs) uses a disposable loopback account with a stub draft provider and fresh session cookies in `LOCAL_TEST_SESSION` and `LOCAL_SECOND_SESSION`. The stub returns “Original test draft” for the description field.

## Optional AI drafting

Run migrations through 006 before starting the API. Set `ONTOWEB_OPENAI_API_KEY` only on the API deployment. Leaving it empty disables drafting. Workers keep their offline network policy. A preview is local to the service. Only the confirmed POST requests inference. No provider tools, external lookups, automatic retries or background generation are enabled.

Open **AI drafts and definition refinement** to choose up to five fields. New assessments include existing definitions for the upstream FX010 refinement, bounded to 1,000 terms and 1 MiB per assessment. Run current checks on older reports to enable this. Each preview binds the reviewer, assessment, exact provider inputs and model to a short-lived ticket. The browser requests one field at a time after approval. Cancelling leaves the current request to finish and sends no further requests. Each completed response is private to the reviewer and survives reopening the assessment. Review draft moves it into a saved edit. Editing always requires a fresh acceptance. Only accepted changes go to the offline worker. The original property, language handling, patch and record come from the upstream refinement function.

The daily limits default to 20 provider attempts per signed-in account across all workspaces and 500 for the whole deployment. Set `ONTOWEB_DRAFT_DAILY_LIMIT` and `ONTOWEB_DRAFT_SITE_LIMIT` to lower them. Reservations are atomic across replicas and reset at midnight UTC. A failed provider call still consumes one reservation. The counter stores a pseudonymous account identifier, date and count. Guest sessions have no paid requests.

Each attempt is limited to 6,000 bytes for the serialized model request including the schema, and 400 generated tokens. Recheck [GPT-4.1 mini pricing](https://developers.openai.com/api/docs/models/gpt-4.1-mini) when changing models or limits. These limits apply only to this application. Use a dedicated project key and maintain provider billing controls separately.

## Validation and release

Run the service and engine suite as described in the [README](../README.md). The [browser workflow](../scripts/toolkit.browser.test.mjs) expects a disposable local service on 127.0.0.1 port 4203 with guest access, working storage, its own database and a job runner. It creates temporary workspaces and exercises real downloads. The [source picker](../scripts/source-picker.browser.test.mjs) and analytics tests use intercepted responses with the loopback server in `scripts/analytics-preview.py`.

The ZIP reader in `static/vendor/zip-reader.js` loads on the first ZIP selection. To rebuild it, use a temporary npm project with `@zip.js/zip.js@2.28.2` and `esbuild@0.25.12`. Re-export `ZipReader` and `BlobReader` from `./node_modules/@zip.js/zip.js/lib/zip-core-native.js` in `reader.js`, then run `esbuild reader.js --bundle --minify --format=esm`. Retain the package version and BSD license at the top of the bundle.

Apply migration 003 before enabling these controls. Upgrade the worker image and dispatcher before the web API. Drain any older processes that cannot carry build settings. Roll back the API first and let configured jobs finish before reverting workers. The additive column can stay in place.

## Interoperability scoring

Choose **Interoperability** after assessing your source and at least one reference. Use **Add reference** for up to five distinct references. Inputs share a 20 MiB limit, with up to 10 MiB per file or project. For a project the worker reads the root. Each saved result owns its snapshots. Reference IDs are positional so projects with identical root filenames stay distinct. **Model and reference versions** shows the engine revision, model revision and SHA-256 of each input.

- **Reference alignment** runs the original local matcher without loading a model. Inspect shared IRIs, lexical candidates, explicit mappings and hierarchy traversal in the entity table. The alignment controls apply to all three modes.
- **Cross-domain (CDI)** adds the generality of source class definitions using the five upstream specificity levels. The original engine combines generality and alignment using the selected weight. The default weight is 1 and the default threshold is 0.5. Classes without definitions contribute zero under the original formula. With no definitions, the hosted report withholds CDI.
- **Scientific (SI)** also measures CDI for scientific fields outside the source field. The worker uses the original OECD field taxonomy and upper-level exclusions. It classifies titles and descriptions locally unless you choose the fields. The default minimum reference probability is 0.15. SI counts other fields with CDI of at least 0.3 by default. Normalised SI divides by the full number of other fields, including fields without a reference. Check the actual reference coverage before interpreting this measure.

The UI supports one optional field override per reference. In the API, use `additional_reference_job_ids` for up to four additional completed runs. The `alignment` object accepts `scoring` values `alignment`, `cdi` and `si`. SI accepts a `home_domain` field code and an ordered `reference_domains` array of code lists, one per reference. An empty list for a reference means automatic assignment.

Model scoring supports 200 distinct definitions of up to 16,000 characters each. Text and hypothesis pairs use up to 512 tokens, truncating only the source text. The inference time budget is 145 seconds within the existing worker deadline. Missing or invalid model files, a timeout and missing definitions leave alignment available. An empty reference prevents full scoring. An unknown field assignment or lack of any reference outside the home field leaves SI unavailable. With usable references below the threshold, zero is a valid result.

### Reproducing the scores

Use the synthetic [source](../tests/fixtures/study-design.ttl), [ecology](../tests/fixtures/ecology.ttl) and [physics](../tests/fixtures/physics.ttl) fixtures. These examples test the calculation and are not a representative scientific corpus. Select Scientific, keep both references and accept the defaults.

The worker uses the FP32 ONNX export of [cross-encoder/nli-MiniLM2-L6-H768](https://huggingface.co/cross-encoder/nli-MiniLM2-L6-H768/tree/b95119ce93d3e065de6214e38cd4a97b0f2f2c6d) at revision `b95119ce93d3e065de6214e38cd4a97b0f2f2c6d` under the [Apache 2.0 licence](../src/ontoreview_web/MiniLM-LICENSE.txt). It uses the original OntoReview 1.0.13 classifier templates, local reference matcher, CDI and SI functions. MiniLM is a hosted configuration choice. Results can differ from an installation using the upstream default BART model.

For an independent comparison, provide the same revision's local Transformers snapshot with safetensors weights, configuration, vocabulary and tokenizer. Run `python scripts/compare-scoring.py /path/to/snapshot` in an offline environment with the pinned OntoReview engine, CPU PyTorch 2.8.0 and Transformers 5.27.1. Install the hosted runtime as described in the README and run `uv run --locked pytest tests/test_scoring.py` with `ONTOREVIEW_NLI_DIR` set.

Three repeated original runs gave identical values. Three fresh worker runs matched alignment, specificity levels, field assignments and counts exactly. The largest observed absolute CDI difference was below 0.00000005. The regression test allows 0.00001 absolute error for floating-point outputs and requires exact discrete results.

| Metric | Original pipeline | Hosted worker |
| --- | ---: | ---: |
| Alignment | 0.9 | 0.9 |
| Definition generality | 0.35272823 | 0.35272827 |
| CDI | 0.50682247 | 0.50682251 |
| Scientific fields covered | 2 | 2 |
| Normalised SI | 2 / 41 | 2 / 41 |

The pinned graph is 328,649,957 bytes. On the release host, alignment alone used about 0.6 CPU seconds and 56 MiB peak process memory. CDI used 2.3 CPU seconds and 577 MiB. SI with automatic fields took 7.1 to 7.7 seconds of worker time and 6.8 to 7.4 CPU seconds, with a peak below 580 MiB. A separate 200-definition run used 61 CPU seconds and 579 MiB. These estimates exclude queueing, image transfer and pod startup. Inference uses local CPU only and makes no paid provider calls.

## GitHub Pages

Run migration 008 before the web rollout. Both guests and members may publish a completed website they can open. The isolated /publish document uses its own content security policy, with no tracking, feedback scripts or third-party frames. A personal access token stays in browser memory and goes only to api.github.com. The API and workers do not hold GitHub credentials. Use the linked one-day fine-grained token form. Select a dedicated public repository, grant Contents, Pages and Administration write access and confirm the owner. GitHub requires Administration and Pages to enable a site. Repository creation also needs access to newly created repositories.

The browser reads the authenticated site.zip artifact with the bundled ZIP reader. It publishes the static files directly from the selected branch root with .nojekyll. No workflow permission or workflow file is needed. The default destination is gh-pages. A new empty repository gets an initial .nojekyll on its default branch so the Git data API can create a tree. The publisher checks the target before confirmation and again immediately before writing. It refuses to replace unrelated branches, custom domains or existing sites with a different source. Publication commits contain the generated tree ID in the commit message. Manual edits interrupt automatic updates. Matching trees skip the commit, changed trees use the previous tip as their parent and update without force.

The last 20 browser-reported receipts per user and job are private. The server accepts structured metadata only, rechecks workspace membership and requires a completed website artifact. A receipt is a convenience link, never an authorization decision. The UI checks the commit reported by the Pages build before showing the live link. If the tab is closed during a build, reconnect and check its status in publication history. Guest conversion moves receipts along with the job. Deleting the run cascades to receipts and leaves public GitHub content unchanged.

The browser test in scripts/pages.browser.test.mjs expects a loopback service on port 4208, LOCAL_TEST_SESSION for a disposable member and the Night Sky Atlas fixture. It intercepts GitHub requests and exercises a signed-in Chromium user and a WebKit guest. Tests include failed activation, retry, unrelated work, stale builds, unchanged uploads and non-forced updates. No external repository is modified.
