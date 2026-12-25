# Service architecture

## Identity and workspace access

Keycloak is the authority for accounts, organisations and membership. Registration uses the existing account flow. The application never stores passwords or a second membership table.

Sign-in uses OpenID Connect authorization code flow with PKCE, state and nonce validation. The callback validates the signed identity, issuer, audience, expiry and verified email. PostgreSQL stores an expiring opaque session by its SHA-256 hash. Identity-provider tokens are not retained in the session.

A personal workspace is created on first use, keyed by issuer and subject. Organisation workspaces reference native Keycloak organisation IDs. Membership is fetched again for every organisation-scoped operation. A provider outage denies access rather than trusting stale membership. Current organisation members share assessment access. Owner and administrator operations are not implemented yet.

Configure two dedicated clients:

1. A confidential OIDC client for browser login. Allow exact callback URLs, enable the authorization code flow and require PKCE S256. Verify registration and email delivery in the chosen realm.
2. A server-side service client for native organisation membership lookup. Its credentials remain in the API process. Check permissions against the installed Keycloak version. Older releases require broader administration permissions than newer releases. Provisioning or upgrading Keycloak is a separate infrastructure operation.

The adapter uses `GET /admin/realms/{realm}/organizations/members/{member-id}/organizations`. It does not create organisations, invite members or grant roles. Those operations and their top-left management controls are the next identity increment.

## Preserve the original interface

Retain OntoReview’s original branding, dark sidebar, typography, compact page headings and card styles. Only account login and organisation controls are new interface elements. No shared Dobriy AI theme is applied to the application.

The presentation adapter reads literal CSS and navigation data from the pinned upstream package, without importing its stateful NiceGUI application. Brand assets come from the same package. The compatibility test fails if that presentation contract changes. Quality issues reads saved upstream findings through an authorized same-origin endpoint. Compare and Interoperability queue actual upstream analysis from two saved inputs. Term database browses extracted terms or the upstream read-only bundled SQLite snapshots. Settings provides browser-local display preferences and explicit capability information.

## Two domains, one service

Both `https://ontoreview.net` and `https://ontoreview.org` serve the same application and data. Neither redirects to the other. Register both exact `/auth/callback` URLs with Keycloak and list both origins in configuration.

Cookies are host-only, HttpOnly and Secure on HTTPS. Each server-side session is bound to its origin. A session from one host cannot authenticate on the other. Keycloak SSO lets the second host establish its own session through the shared account flow. Signing out clears the current host's application session, not all other product sessions.

The API rejects unknown hosts and requires same-origin requests for mutations. It does not enable cross-origin API access. Use a separate loopback-only configuration for local HTTP. In production, preserve the public Host header through ingress. Health probes must also supply an allowed Host header. The application does not trust arbitrary forwarded headers.

## Hosted builds

The browser sends allowlisted settings with the original file in the X-OntoReview-Options header or in an analysis request for an authorized stored input. File data stays separate from settings. Only the worker parses the ontology. Migration 003 adds a JSONB options column with the existing default behavior. Field values for pending edits are transient job data and are removed from the column on completion or failure. They are never exposed in history.

The worker regenerates proposed edits against the original source and settings. It checks each decision against a fingerprint of the suggestion, fields and options before writing a separate version, patch and record. A documentation build after accepted edits uses that version. Each generated file is limited to 8 MiB and the entire stored result, including base64 downloads, to 16 MiB. Optional exports can be omitted to retain a usable assessment. The browser result endpoint returns only the file names and sizes. The attachment endpoint rechecks membership and forces a non-executable download. A complete JSON download from the object store includes the data.

## Storage ownership

| Store | Contents | Authority |
| --- | --- | --- |
| Keycloak | Accounts, organisations, memberships | Identity and access |
| Dedicated PostgreSQL | Hashed sessions, workspace references, jobs, build settings, pending fix choices, hashes, engine revision, summary and object keys | Durable state |
| Private S3 bucket | Original ontology files and JSON results with private downloads | File bytes |
| Temporary storage | Bounded upload buffering and disposable worker files | Execution only |

S3 keys are assigned by the server as `workspaces/{workspace}/jobs/{job}/input.ext`. Browser-supplied names do not control object paths. Downloads require a fresh workspace access check, then redirect to a signed attachment URL valid for 60 seconds. Such a URL remains usable until it expires, even if membership is revoked in that interval.

Upload buffering uses a temporary file that is closed and removed on exit. Accepted input bytes are hashed before the job is queued. A failed write attempts deletion, including when a timeout could conceal a completed remote write. PostgreSQL retains the job and object references if cleanup fails. Deletion first marks the job as deleting, removes its objects, then removes the row. A repeated DELETE retries interrupted deletion.

Saved assessments remain until explicitly deleted. There is no automatic retention expiry or background object cleanup yet. Set storage budgets and monitor retained data. The `recover` command expires sessions and marks interrupted uploads or expired worker leases as failed. The dispatcher runs this recovery before each claim. Recovery does not remove S3 objects.

## Assessment execution

The implemented upload path is:

1. Validate the session and selected workspace membership.
2. Reserve an upload record transactionally, enforcing one active job per user, three per workspace and 100 globally by default.
3. Stream at most 10 MiB of RDF or self-contained LinkML into temporary storage, then store it privately in S3.
4. Record its hash and size, then transition the job to queued.

The web process does not parse RDF or evaluate ontologies. Queue claims use PostgreSQL row locks with `SKIP LOCKED`. Completion requires the current unexpired lease. History and job state survive an API restart.

Run `python -m ontoreview_web.dispatcher` as a separate trusted deployment. It claims a job, verifies its input hash and engine revision, creates a disposable Kubernetes Job, collects the result, stores it in S3 and completes the lease. The result contract and original input hash are verified before publication. A database reference is saved before writing the result object so interrupted writes remain discoverable for cleanup.

The dispatcher stages input and retrieves output through Kubernetes exec, using a length-prefixed input envelope and bounded result output. Ontology content stays out of pod logs and Kubernetes resource objects. Workers receive no account, database, S3 or Kubernetes service credentials. Their pods use a read-only root filesystem, non-root user, dropped capabilities, bounded emptyDir volumes, a 512 MiB memory request, 1 GiB memory limit and a five-minute deadline. Java has a 384 MiB heap cap. The dispatcher deletes each Job after collection. The deadline and finished-job TTL also bound cleanup after a dispatcher failure.

Worker network isolation requires the deployment to deny all ingress and egress for pods labelled `app=ontoreview-assessment`. Kubernetes manifests alone do not establish that the network plugin enforces these rules. Verify blocked public, cluster and DNS connections in the actual cluster. The dispatcher needs namespaced access to create, inspect and delete Jobs, list pods and execute commands in them. The API needs no Kubernetes privileges. Run one dispatcher initially. Cancellation and automatic cleanup of stale output objects remain future work.

The quality adapter runs built-in rules, OntoCheck, offline IRI validation, ROBOT reports and HermiT or ELK reasoning. ROBOT 1.9.11 and NLTK stopwords are checksum-verified at image build time. Each ROBOT command has a 90-second timeout. Remote imports, network lookups, OOPS!, AI, telemetry and configuration discovery remain disabled in the worker. An import-free copy of the graph goes to OWLAPI, while rules and IRI checks retain import declarations. Reasoning therefore covers uploaded axioms only. The IRI cache lives in a temporary directory and is deleted after evaluation. Its vocabulary provenance stays in the result. Missing runtime dependencies are explicit evaluator failures. The adapter rejects unexpected installed plugins and adds a term inventory under the versioned `web` extension. Older saved results retain their original coverage. A user can rerun the retained input to create a new assessment without another upload.

`POST /api/workspaces/{id}/analyses` accepts only saved run IDs and an allowlisted profile. All inputs must be completed quality runs in the currently authorized workspace. Quotas apply before storage reads. Each comparison or interoperability job owns a JSON snapshot of the selected inputs, including their names, IDs and hashes. It does not depend on the lifetime of earlier jobs. Deleting the original run therefore does not delete copies in a comparison. The Help screen explains this ownership.

Individual ontology inputs remain limited to 10 MiB. The combined input limit is 20 MiB. The server-created bundle is bounded to 30 MiB, including base64 overhead. Worker staging allows this size only for paired profiles. Each embedded file is hash-checked and written under a generated local filename. Results remain bounded to 16 MiB. Worker scratch is 128 MiB and the ephemeral-storage limit is 512 MiB. No RDF parsing moves into the API.

Comparison calls upstream `ontoreview.diff.compare` with imports disabled and retains its added, removed, modified and metadata statements. Interoperability uses the [offline scoring profile](interface-map.md#interoperability-scoring). The application selects one source and up to five references. The API checks every workspace membership, run state, aggregate size and hash before passing immutable snapshots to the worker. Only the worker loads the classifier, using the local CPU provider with outbound networking disabled.

The result endpoint rechecks membership before reading private S3 bytes, verifies the profile schema and returns no-store JSON. The browser renders ontology labels and statements as text. A workspace change discards displayed results and prevents in-flight results from the previous workspace from appearing. Bundled term queries use a read-only SQLite connection, bounded pagination and escaped, parameterized search.

## Operations and configuration

Use the existing infrastructure workflow for Kubernetes, TLS, secrets and rollout. Application source does not contain environment-specific manifests. Keep the database and object store independently backed up, with a defined deletion policy.

Configuration uses `ONTOWEB_` environment variables or an explicitly supplied private env file. [.env.example](../.env.example) lists the supported settings. Keep the session signing secret stable across API replicas. Apply migrations with a migration-capable database role, then run the API with only the table permissions it needs.

`/health/live` checks the process. `/health/ready` checks the database migration table. Readiness does not currently certify S3 or Keycloak connectivity. Check actual login and upload, read and delete operations as deployment acceptance checks.

The container image is built from the locked dependencies and runs as an unprivileged user. Pin the same immutable image digest for the API, dispatcher and workers. Configure TLS ingress, both allowed origins, private storage, exact identity callbacks and a dedicated database in the infrastructure repository. Run migrations before serving requests. Keep database and object-store recovery procedures with the deployment.

Deployment acceptance covers login on both domains, shared workspace history, a real upstream assessment, original and result downloads, deletion and worker isolation. The [interface map](interface-map.md) lists the supported settings, output choices and remaining local workflows.

## Optional external checks

Apply migration 007 before updating the service. Each provider starts paused. Use the API deployment's CLI to release each independently after testing the previous one.

```sh
ontoreview-web external oops enable
ontoreview-web external iri enable
ontoreview-web external ols enable
ontoreview-web external endpoints enable
```

Replace `enable` with `disable` to pause one provider across all replicas. Existing outcomes remain readable. The rollout switches never authorise transfers.

* The network-isolated worker uses the assessed root graph to prepare an RDF/XML copy up to 1 MiB, a single named HTTPS ontology IRI, up to 50 external class or property references and up to 10 declared endpoints. It drops the optional inputs first when a result would exceed the storage limit. Reassess older uploads to populate the preview.
* A signed-in reviewer selects a server-prepared target under **Quality issues → External checks**. Reading the report or preview causes no provider traffic. A signed 15-minute preview binds one account, workspace, assessment, check, target and content digest. An explicit approval and an unused ticket are required for every attempt. The API checks workspace membership and the rollout switch again before dispatch.
* OOPS! receives the root graph as RDF/XML. A completed ROBOT report excludes the three overlapping pitfalls. OLS receives an exact IRI for term or property matching. Resolution sends an HTTPS GET and compares the returned headers. OntoCheck endpoint probes send the upstream read-only one-row SPARQL query or a HEAD request for a dump. The latter two test HTTP 200 availability only. No imports are fetched by the application.
* The API starts a short-lived subprocess with no inherited application settings. Only HTTPS port 443 is permitted. Host resolution occurs after consent, with pinned public IPv4 addresses and TLS hostname verification. Redirects, credentials in URLs and supplied query strings are excluded. Responses are limited to 2 MiB and the process to 24 seconds. A scan displays up to 50 findings and eight affected terms per finding. Provider errors leave the local assessment unchanged.
* The database enforces 20 attempts per account and 500 across the site per UTC day. One attempt per account and two site-wide may run concurrently. No external data is sent to analytics. Private outcomes are stored separately and deleted with the job. The usage table contains pseudonymous account hashes, timestamps, ticket IDs and completion flags. Reservations older than a day are pruned on the next attempt.
* Use the synthetic fixture `tests/fixtures/external.ttl` for release checks. Confirm that no calls occur before preview and approval, confirm one check, reopen the report and compare the unchanged local result. Check both endpoints separately. The automated test suite uses provider doubles and never submits the fixture to a live provider.
