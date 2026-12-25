# OntoReview Web

A web service companion to [OntoReview](https://github.com/sensein/ontoreview), for assessing ontologies in personal and organisation workspaces.

The service supports Keycloak sign-in, personal and existing organisation workspaces, private S3 uploads, isolated assessment workers and persistent history. Upload RDF or a self-contained LinkML schema, configure checks, review fixes and generate a revised copy. [Local projects](docs/interface-map.md#local-projects) support RDF imports, multilingual websites, collections and competency questions. Export a website, portable HTML, Markdown or a MyST project. Compare saved versions, measure [alignment, CDI and SI](docs/interface-map.md#interoperability-scoring) and browse terms. The [interface map](docs/interface-map.md) covers each original action and its hosted limits.

When enabled, signed-in reviewers can request an AI draft for an eligible fix. [Setup and quotas](docs/interface-map.md#optional-ai-drafting) describe the separate API credential and daily limits.

Available at [ontoreview.net](https://ontoreview.net) and [ontoreview.org](https://ontoreview.org). Both addresses serve the public homepage at `/` and the application at `/app`, sharing the same service and data. Existing application hash bookmarks redirect to `/app`. Sign-in returns to the application, while signing out returns to the homepage.

## Repository boundary

| Repository | Responsibility |
| --- | --- |
| `sensein/ontoreview` | Parsing, checks, evaluation, repairs, documentation and the local application |
| `Dobriy-AI/ontoreview-web` | Accounts, workspace access, browser workflows, durable jobs and private files |
| Infrastructure repository | Kubernetes, identity client registration, secrets, ingress and rollout |

The engine is an immutable Git dependency, not a copied source tree. Improve ontology behaviour upstream, then update the pin and run compatibility tests. See [upstream updates](docs/upstream.md).

Keycloak owns identity, organisations and membership. PostgreSQL owns sessions, workspace references and job metadata. S3 owns original files and results. Temporary files belong on disposable worker storage. The public repository contains no deployment credentials or private style-package source.

## Run locally

Use Python 3.12 or 3.13, [uv](https://docs.astral.sh/uv/) and a dedicated PostgreSQL 16 database.

```sh
uv sync --locked
```

Copy [.env.example](.env.example) to a private location outside this checkout. Set the database URL and a random session secret of at least 32 characters. Keep the loopback origin for local work. S3 and identity settings can be left empty to inspect the signed-out interface.

```sh
uv run --locked ontoreview-web --env-file /private/path/service.env migrate
uv run --locked ontoreview-web --env-file /private/path/service.env serve --port 4199
```

Open **http://127.0.0.1:4199/** for the homepage or **http://127.0.0.1:4199/app** for the application. Migrations are explicit and are not run by starting the server. Configure a dedicated Keycloak client and private S3 bucket to exercise login and uploads. See [configuration and architecture](docs/architecture.md).

Preserve OntoReview’s original interface design. The web shell reads the original stylesheet and navigation icons directly from the pinned upstream package. The refined OntoReview logo is shared with the homepage. Add organisation selection at the top left and the account control below Environment. Do not apply Dobriy AI branding or a replacement theme. All navigation sections have hosted views. Check coverage and interoperability results state which evaluators and scores actually ran.

## Test

Install Java 17 and the pinned quality runtime before running engine tests. The installer verifies SHA-256 checksums for ROBOT 1.9.11 and the NLTK stopwords archive. The container image includes both.

```sh
python scripts/install-quality-runtime.py /private/path/quality
export PATH="/private/path/quality:$PATH"
export NLTK_DATA=/private/path/quality/nltk_data
```

```sh
# Without a database, PostgreSQL integration tests are skipped.
uv run --locked pytest -q

# Use only a disposable database named ontoreview_test. Tests truncate its tables.
export ONTOWEB_TEST_DATABASE_URL='postgresql://test:test@127.0.0.1:5432/ontoreview_test'
uv run --locked pytest -q

# Run the real upstream checks against a trusted local fixture.
uv run --locked ontoreview-web-check tests/fixtures/example.ttl
```

CI runs the full suite against PostgreSQL on both supported Python versions. Identity tests exercise PKCE and signed ID tokens through a simulated provider. Storage tests use controlled S3 responses. These tests do not establish live identity configuration, bucket permissions or Kubernetes isolation.

For local CDI and SI, set the model directory and install the pinned assets before running the worker. The production image includes them.

```sh
export ONTOREVIEW_NLI_DIR="$PWD/.runtime/nli"
uv run --locked python scripts/install-nli.py "$ONTOREVIEW_NLI_DIR"
```

## Source map

| Module | Purpose |
| --- | --- |
| `app.py`, `static/` | HTTP access checks and browser interface |
| `landing/` | Public marketing page, original project links and locally served assets |
| `presentation.py` | Upstream stylesheet and brand assets, without starting the local UI |
| `identity.py` | Native Keycloak organisation membership adapter |
| `database.py`, `migrations/` | Persistence, quotas and atomic queue transitions |
| `storage.py` | S3 operations and short-lived download links |
| `engine.py` | Adapters for upstream quality checks, version comparison and interoperability |
| `reviews.py`, `contracts.py` | Authorized result retrieval, input snapshots and bounded analysis contracts |
| `dispatcher.py` | Queue leases, isolated Kubernetes Jobs and private result storage |
| `worker.py` | Bounded input staging and one assessment per disposable pod |
| `settings.py`, `cli.py` | Configuration and explicit operations |

Coverage lists enabled evaluators, failures, skipped metrics and their reasons. ROBOT and the selected reasoner (HermiT or ELK) each have a 90-second limit and evaluate only uploaded axioms. Ordinary assessments stay offline. Signed-in reviewers can separately preview and approve OOPS!, live IRI resolution, OLS or endpoint checks from **Quality issues → External checks**. IRI verification uses the bundled vocabulary snapshots and retains their provenance. Older reports keep their original coverage. Use **Run current checks** to save a new assessment from a retained upload.

Organisation creation and invitations, automatic retention cleanup and cancellation remain unavailable. The [architecture document](docs/architecture.md) describes the implemented boundaries and deployment requirements.
