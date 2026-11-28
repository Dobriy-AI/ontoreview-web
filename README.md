# OntoReview Web

A web service companion to [OntoReview](https://github.com/sensein/ontoreview), for assessing ontologies in personal and organisation workspaces.

The service supports Keycloak sign-in, personal and existing organisation workspaces, private S3 uploads, isolated assessment workers and persistent history. Upload a Turtle or RDF/XML ontology and review readable quality findings, affected terms and check coverage. Compare saved versions, assess alignment with a reference ontology, browse terms and download the results. Quality assessment runs OntoReview's built-in rules.

Available at [ontoreview.net](https://ontoreview.net) and [ontoreview.org](https://ontoreview.org). Both addresses use the same service and data. The interface retains OntoReview's original design.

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

Open **http://127.0.0.1:4199/**. Migrations are explicit and are not run by starting the server. Configure a dedicated Keycloak client and private S3 bucket to exercise login and uploads. See [configuration and architecture](docs/architecture.md).

Preserve OntoReview’s original interface design. The web shell reads the original stylesheet, logo and navigation icons directly from the pinned upstream package. Add organisation selection at the top left and the account control below Environment. Do not apply Dobriy AI branding or a replacement theme. All navigation sections have hosted views. Check coverage and interoperability results state which evaluators and scores actually ran.

## Test

```sh
# Without a database, PostgreSQL integration tests are skipped.
uv run --locked pytest -q

# Use only a disposable database named ontoreview_test. Tests truncate its tables.
export ONTOWEB_TEST_DATABASE_URL='postgresql://test:test@127.0.0.1:5432/ontoreview_test'
uv run --locked pytest -q

# Run the real upstream rules against a trusted local fixture.
uv run --locked ontoreview-web-check tests/fixtures/example.ttl
```

CI runs the full suite against PostgreSQL on both supported Python versions. Identity tests exercise PKCE and signed ID tokens through a simulated provider. Storage tests use controlled S3 responses. These tests do not establish live identity configuration, bucket permissions or Kubernetes isolation.

## Source map

| Module | Purpose |
| --- | --- |
| `app.py`, `static/` | HTTP access checks and browser interface |
| `presentation.py` | Upstream stylesheet and brand assets, without starting the local UI |
| `identity.py` | Native Keycloak organisation membership adapter |
| `database.py`, `migrations/` | Persistence, quotas and atomic queue transitions |
| `storage.py` | S3 operations and short-lived download links |
| `engine.py` | Adapters for upstream rules, version comparison and local-reference alignment |
| `reviews.py`, `contracts.py` | Authorized result retrieval, input snapshots and bounded analysis contracts |
| `dispatcher.py` | Queue leases, isolated Kubernetes Jobs and private result storage |
| `worker.py` | Bounded input staging and one assessment per disposable pod |
| `settings.py`, `cli.py` | Configuration and explicit operations |

Organisation creation and invitations, automatic retention cleanup, cancellation, repairs, documentation export, external evaluators and full model-based CDI/SI scores are not yet available. The [architecture document](docs/architecture.md) describes the implemented boundaries and deployment requirements.
