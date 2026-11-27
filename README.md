# OntoReview Web

Public ontology assessment with simple registration, private workspaces and organisation collaboration, powered by [OntoReview](https://github.com/sensein/ontoreview).

This repository is the web service companion to the upstream engine. It contains an initial rules-only adapter, real-engine compatibility tests and the implementation design. The hosted UI, login, organisation integration and Kubernetes deployment are planned and are not implemented yet.

## Repository boundary

| Repository | Responsibility |
| --- | --- |
| `sensein/ontoreview` | Parsing, checks, evaluation, repairs, documentation and the local application |
| `Dobriy-AI/ontoreview-web` | Registration and login integration, organisation access, browser workflows, durable jobs, private artifacts and service workers |
| Infrastructure repository | Environment-specific Kubernetes configuration, identity client registration, secrets, ingress and rollout |

The web repository consumes an immutable upstream commit. Engine improvements are contributed upstream, then adopted by updating the dependency and passing compatibility tests. There is no copied engine tree to reconcile. See [the update procedure](docs/upstream.md) and [service architecture](docs/architecture.md).

## Run the engine integration locally

Use Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked ontoreview-web-check tests/fixtures/example.ttl
```

This runs the actual upstream rules on a small local fixture and prints the upstream JSON result. Checks can report ontology problems without failing the execution. Other evaluators are explicitly off, with their coverage preserved in the result. Telemetry, imports, AI and local configuration discovery are disabled by the adapter. Unexpected installed OntoReview plugins cause an error.

The adapter is a development boundary, not a parser sandbox. Public uploads must execute in isolated workers with network and filesystem restrictions before this becomes an internet-facing service. No HTTP upload endpoint exists in this initial version.

## First hosted experience

Anyone can register through the shared Dobriy AI account flow. Existing account holders use the same sign-in. The account control sits at the bottom left, immediately below Environment. Organisation selection and management sit at the top left, following the existing shared application shell.

Identity comes from Keycloak. Organisations and membership come from Nexus. Ontology data remains private to its workspace unless a later sharing feature explicitly publishes it. Execution runs as bounded jobs on the existing Kubernetes platform.

The first implementation increment is login, organisation selection and a persistent job model. Upload execution follows once ownership checks and worker isolation are verified.
