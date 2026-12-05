# Guest access

Visitors opening `/app` without a valid session are redirected to `/auth`. This branded entry screen offers one sign-in or account-creation button leading to the identity provider, and a native POST form to continue without an account. Signed-in visitors go straight to the application. An existing guest cookie resumes its workspace without extending its expiry. Guest mode also works when OIDC is not configured.

Guest workspaces last 24 hours by default. They offer uploads, the complete quality report, comparison, interoperability, the term database and downloads through the same isolated workers as account assessments. The app shows the expiry and links to sign-in. Clearing cookies loses access. Ending a guest session makes its workspace expire immediately. Nothing is publicly shared by entering guest mode.

Tokens contain 256 bits of randomness, are hashed in PostgreSQL and are delivered in origin-bound HttpOnly, SameSite cookies, secure on production origins. Guest creation uses the existing exact-Origin CSRF boundary. The entry page uses a same-origin referrer policy so native forms also work without JavaScript. Other pages retain their existing policy. Guests never query Keycloak organisation membership and cannot access account or other guest workspaces.

After a verified OIDC callback, an unexpired guest workspace belonging to the current browser is merged into the account's personal workspace. Existing account history remains. This transfer, old-session invalidation and new-session creation happen in one database transaction. Original object keys and job creator IDs remain unchanged so active workers can finish. Admission checks include adopted active jobs. Failed or unverified sign-in leaves guest work intact. Expired work cannot be adopted.

The dispatcher skips expired guest jobs and removes expired input and result objects before deleting their database references. Failed object deletion is retried. Running or uploading jobs are allowed to finish or reach the existing timeout recovery before removal. Cleanup never selects account workspaces. Access ends at expiry, while physical cleanup follows on the dispatcher loop after any current assessment finishes. Download URLs retain their existing 60-second lifetime.

Settings, with their defaults:

| Environment setting | Default | Purpose |
| --- | --- | --- |
| `ONTOWEB_GUEST_SECONDS` | `86400` | Absolute guest lifetime |
| `ONTOWEB_MAX_GUEST_WORKSPACES` | `500` | Temporary workspaces, including cleanup backlog |
| `ONTOWEB_MAX_GUEST_ACTIVE_JOBS` | `4` | Global guest upload, queued and running limit |
| `ONTOWEB_MAX_GUEST_JOBS` | `12` | Retained jobs per guest workspace |

Existing 10 MiB uploads, per-user concurrency, global queue limits, ingress throttling and worker isolation remain in force. Guest quota checks are serialised across replicas in PostgreSQL. Guest capacity is separate from signed-in capacity. Deleting older guest runs frees their retained-job allowance.

Apply migration `002_guest_access.sql` before updating the web and dispatcher images. The migration is additive to existing accounts, sessions and assessments. Deploy the dispatcher from this release so guest cleanup runs. Worker execution and its result contracts are unchanged. Rollback must not remove guest cleanup while guest workspaces still exist.

Registration uses Keycloak's `prompt=create` with the existing state, nonce and PKCE flow, as documented in the [Keycloak administration guide](https://www.keycloak.org/docs/latest/server_admin/#_authentication-flows). Password handling stays with the identity provider.

The hero player uses the recording's central 1110 pixels within its 1280 by 720 image to fill the frame. The expand control can reveal the full player and all native controls. The caption and overlaid close button are removed. Escape returns to the screenshot when keyboard focus is on the page. YouTube runs in a cross-origin frame, so its focused keyboard handling stays with YouTube. The linked YouTube mark is the [published vector wordmark](https://commons.wikimedia.org/wiki/File:YouTube_Logo_2017.svg).
