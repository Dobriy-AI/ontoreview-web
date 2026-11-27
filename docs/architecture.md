# Hosted service architecture

## Access and interface

Registration is open to anyone. Assessment requires a signed-in account. Reuse the existing Keycloak registration and sign-in presentation, with no second password database. Use OpenID Connect authorization code flow with PKCE, state and nonce validation, and a server-managed session. The hosting plan must verify that the chosen realm permits public registration and email delivery before launch.

Use the shared application style package and existing organisation-switcher conventions. Keep private package source out of this public repository. Supply any private build dependency through an authorized build credential and pin its version.

| Position | Behaviour |
| --- | --- |
| Top left, below the product header | Current organisation, switching, creation and authorised management |
| Main sidebar | Assessments and subsequent review/documentation workflows |
| Bottom left | Environment, then account control immediately underneath |
| Account control | Sign in when signed out, identity and account actions when signed in |

The product header uses **Dobriy AI** with a lighter vertical separator and OntoReview at the same size. Retain keyboard operation, labelled controls and the shared compact-screen drawer behaviour.

Nexus is the organisation and membership authority. Keycloak is the identity authority. Reuse a sanctioned server-to-server organisation integration instead of creating a conflicting membership database. The existing product bridge is product-specific, so OntoReview needs its own scoped integration credential and approved contract. Browser-supplied user IDs and organisation IDs never establish membership.

Proposed onboarding creates a personal workspace without asking for a company name. Shared organisations remain available through the top-left selector. Confirm the personal-workspace representation against the shared organisation API before implementing it. Proposed permissions are owner management, editor assessment and review, and read-only access where supported. Map these to the authoritative roles, rather than inventing role names in stored claims.

## Job flow

1. Validate the session and selected workspace membership.
2. Store the bounded upload under a server-assigned ID and insert a durable job.
3. A dispatcher claims the job and starts a disposable Kubernetes worker.
4. The worker runs the pinned engine against only that job's input.
5. The API authorizes access to the result and artifact manifest.

The API must not parse RDF or load models. PostgreSQL stores workspace ownership, job state, attempts, hashes and expiry. A transactional queue is sufficient initially. Workers receive neither account sessions nor membership credentials. Only the dispatcher receives the Kubernetes permissions needed to create and monitor jobs.

Every ontology, job, repair and artifact belongs to a workspace. Access must use current authoritative membership. Organisation switching changes scope, and removal from an organisation revokes access to its results. A job ID or artifact filename alone never grants access. Deleting or renaming an organisation must follow the shared authority's lifecycle contract.

Start with Turtle and RDF/XML. The initial repository adapter runs built-in rules only. Offline IRI and OntoCheck profiles follow after their dependencies and resource usage are tested. External services, reasoning and AI need separate profiles with explicit coverage and data destinations.

## Existing Kubernetes platform

Deploy through the established infrastructure workflow. Reuse Keycloak, ingress, certificate management and secret management. Keep application deployments separate from the dispatcher and short-lived worker Jobs. Environment-specific manifests and secrets belong in infrastructure, not in this public source repository.

Workers need restricted network access, a read-only image, bounded temporary storage, CPU and memory limits, and deadlines. Validate actual network-policy enforcement. Choose artifact storage compatible with worker placement across nodes. A volume mounted on one node is not automatically shared cluster storage.

Proposed launch defaults are 10 MiB per ontology, one active job per user, a separate organisation quota, a five-minute baseline deadline and 24-hour artifact retention. These are trial values, not benchmarks or promises. Account and organisation records have a separate retention lifecycle. A registered account does not imply unlimited artifact storage.

## Implementation order and acceptance

1. Register a dedicated identity client, add login/logout and integrate organisation selection. Test failed callbacks, role changes and cross-organisation access.
2. Add durable jobs, private artifact storage and the dispatcher. Verify ownership on every read and write route.
3. Run assessment in isolated workers with cancellation, expiry, restart recovery and bounded resources. Test actual filesystem and network confinement on the target cluster.
4. Add findings and download views, then repairs and documentation. Preserve originals and verify source hashes before applying changes.
5. Validate representative ontology workloads and stage the release before public rollout.

Identity integration follows [Keycloak's OpenID Connect endpoints](https://www.keycloak.org/securing-apps/oidc-layers). This document specifies the intended service. It does not indicate that identity integration or deployment has been completed.
