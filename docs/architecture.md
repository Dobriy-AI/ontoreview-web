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

The presentation adapter reads literal CSS and navigation data from the pinned upstream package, without importing its stateful NiceGUI application. Brand assets come from the same package. The compatibility test fails if that presentation contract changes. Upstream screens still need their actions connected to workspace-owned service APIs, unavailable workflows are not presented as working.

## Two domains, one service

Both `https://ontoreview.net` and `https://ontoreview.org` serve the same application and data. Neither redirects to the other. Register both exact `/auth/callback` URLs with Keycloak and list both origins in configuration.

Cookies are host-only, HttpOnly and Secure on HTTPS. Each server-side session is bound to its origin. A session from one host cannot authenticate on the other. Keycloak SSO lets the second host establish its own session through the shared account flow. Signing out clears the current host's application session, not all other product sessions.

The API rejects unknown hosts and requires same-origin requests for mutations. It does not enable cross-origin API access. Use a separate loopback-only configuration for local HTTP. In production, preserve the public Host header through ingress. Health probes must also supply an allowed Host header. The application does not trust arbitrary forwarded headers.

## Storage ownership

| Store | Contents | Authority |
| --- | --- | --- |
| Keycloak | Accounts, organisations, memberships | Identity and access |
| Dedicated PostgreSQL | Hashed sessions, workspace references, jobs, hashes, engine revision, summary and object keys | Durable state |
| Private S3 bucket | Original ontology files and JSON results | File bytes |
| Temporary storage | Bounded upload buffering and disposable worker files | Execution only |

S3 keys are assigned by the server as `workspaces/{workspace}/jobs/{job}/input.ext`. Browser-supplied names do not control object paths. Downloads require a fresh workspace access check, then redirect to a signed attachment URL valid for 60 seconds. Such a URL remains usable until it expires, even if membership is revoked in that interval.

Upload buffering uses a temporary file that is closed and removed on exit. Accepted input bytes are hashed before the job is queued. A failed write attempts deletion, including when a timeout could conceal a completed remote write. PostgreSQL retains the job and object references if cleanup fails. Deletion first marks the job as deleting, removes its objects, then removes the row. A repeated DELETE retries interrupted deletion.

Saved assessments remain until explicitly deleted. There is no automatic retention expiry or background object cleanup yet. Set storage budgets and monitor retained data. The `recover` command expires sessions and marks interrupted uploads or expired worker leases as failed. The dispatcher runs this recovery before each claim. Recovery does not remove S3 objects.

## Assessment execution

The implemented upload path is:

1. Validate the session and selected workspace membership.
2. Reserve an upload record transactionally, enforcing one active job per user, three per workspace and 100 globally by default.
3. Stream at most 10 MiB of Turtle or RDF/XML into temporary storage, then store it privately in S3.
4. Record its hash and size, then transition the job to queued.

The web process does not parse RDF or evaluate ontologies. Queue claims use PostgreSQL row locks with `SKIP LOCKED`. Completion requires the current unexpired lease. History and job state survive an API restart.

Run `python -m ontoreview_web.dispatcher` as a separate trusted deployment. It claims a job, verifies its input hash and engine revision, creates a disposable Kubernetes Job, collects the result, stores it in S3 and completes the lease. The result contract and original input hash are verified before publication. A database reference is saved before writing the result object so interrupted writes remain discoverable for cleanup.

The dispatcher stages input and retrieves output through Kubernetes exec, using a length-prefixed input envelope and bounded result output. Ontology content stays out of pod logs and Kubernetes resource objects. Workers receive no account, database, S3 or Kubernetes service credentials. Their pods use a read-only root filesystem, non-root user, dropped capabilities, bounded emptyDir volumes, 512 MiB memory and a five-minute deadline. The dispatcher deletes each Job after collection. The deadline and finished-job TTL also bound cleanup after a dispatcher failure.

Worker network isolation requires the deployment to deny all ingress and egress for pods labelled `app=ontoreview-assessment`. Kubernetes manifests alone do not establish that the network plugin enforces these rules. Verify blocked public, cluster and DNS connections in the actual cluster. The dispatcher needs namespaced access to create, inspect and delete Jobs, list pods and execute commands in them. The API needs no Kubernetes privileges. Run one dispatcher initially. Cancellation and automatic cleanup of stale output objects remain future work.

The engine adapter explicitly runs built-in rules with imports, AI, external evaluators, telemetry and configuration discovery disabled. It rejects unexpected installed plugins. This is a configuration boundary, not an execution sandbox. Later profiles can add evaluators with explicit coverage and data destinations.

## Operations and configuration

Use the existing infrastructure workflow for Kubernetes, TLS, secrets and rollout. Application source does not contain environment-specific manifests. Keep the database and object store independently backed up, with a defined deletion policy.

Configuration uses `ONTOWEB_` environment variables or an explicitly supplied private env file. [.env.example](../.env.example) lists the supported settings. Keep the session signing secret stable across API replicas. Apply migrations with a migration-capable database role, then run the API with only the table permissions it needs.

`/health/live` checks the process. `/health/ready` checks the database migration table. Readiness does not currently certify S3 or Keycloak connectivity. Check actual login and upload, read and delete operations as deployment acceptance checks.

The container image is built from the locked dependencies and runs as an unprivileged user. Pin the same immutable image digest for the API, dispatcher and workers. Configure TLS ingress, both allowed origins, private storage, exact identity callbacks and a dedicated database in the infrastructure repository. Run migrations before serving requests. Keep database and object-store recovery procedures with the deployment.

Deployment acceptance covers login on both domains, shared workspace history, a real upstream assessment, original and result downloads, deletion and worker isolation. Organisation management and additional assessment profiles remain separate increments.
