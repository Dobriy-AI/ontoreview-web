# OntoReview analytics

OntoReview has a dedicated Matomo property, **33**, at `https://matomo.dobriy.ai`. It includes `https://ontoreview.net` and `https://ontoreview.org`. Website, entry and application traffic are distinguishable in reports. This source integration follows the live dobriy.ai explicit opt-in measurement model without routing the app through another gateway.

The blue HK privacy panel has Accept analytics and Reject optional buttons. Privacy and Analytics choices links appear on all pages and in the application sidebar. This integration uses a separate, versioned, browser-only OntoReview preference for 180 days. It does not silently inherit consent from another product or synchronize it to an account. No tracker script, requests or analytics cookies are created before acceptance. Withdrawal clears accessible cookies and stops all tabs on the origin. As on dobriy.ai, the explicit choice controls collection, including in browsers with DNT/GPC signals. An expired or invalid choice fails closed.

## Reports

- Page categories for the homepage, About, Imprint, Privacy, entry and nine app views. A raw job hash never leaves the browser. Repeated polls and changing the job within a view do not create pageviews.
- Authored CTA clicks and visibility after one second at least halfway in view. Navigation, public outbound destinations, generic download clicks, sample filters, toolkit tabs, copy outcomes and walkthrough open, close and fit controls.
- Scroll milestones at 25, 50, 75 and 100 percent, plus active-time milestones at 15, 30, 60, 120 and 300 seconds. Hidden tabs and time without recent interaction do not accrue active time.
- Workspace readiness, accepted assessments, observed completion or failure, time from acceptance to observed result and deletion. Runs must be submitted in this document with consent. Reloaded historical runs do not become conversions. Completion while the browser is closed is not measured. Download goals mean a click, not a confirmed transfer. Video events mean player controls, not playback duration or completion inside YouTube.
- Navigation timing and post-consent LCP, layout shifts and slow interactions when supported by the browser. Fixed technical error categories, never exception strings or API bodies.
- Five action dimensions: Surface, Approved campaign, Page category, Deployment and Viewport. Campaign sources are `linkedin`, `newsletter`, `partner`, `qr`, `github`, `youtube`. Campaigns are `ontoreview-launch`, `ontoreview-demo`, `research`, `workshop`, `developer-updates`. Unknown campaign values become `unspecified`. Values persist in the current tab for up to 30 minutes and are removed on withdrawal.
- Four goals: Workspace opened, Assessment accepted, Assessment completed and Report download clicked. Goals use exact authored event actions. No advertising or cross-domain identity linking.

No ontology content, filenames, account details, searches, workspace/report IDs, authentication parameters or arbitrary DOM text are sent. Application links to user-supplied ontology hosts are not recorded as raw outlinks. Referrers use origins only. Requests are bounded to 150 interaction events per view, with short duplicate suppression. Unavailable analytics never blocks product use. Browser feature detection is disabled after consent is applied. The existing server uses two-byte IP masking and cookie-only recognition with random fingerprint fallback. Existing retention is 180 days for raw visits and 25 months for aggregated reports.

## Operations

The locally served `static/matomo.js` is the production service's BSD-3-Clause SDK, fetched on 4 December 2026. Its licence header is preserved. Upstream SHA-256: `dbefc0fa9b6b7680a9a1c1e5a0f0cc7c8ae3c41a7b15c206a144963cb36a073d`. A small local patch rechecks consent immediately before Beacon, deferred XHR and image fallback sends. This prevents events queued during the SDK startup delay from leaving after withdrawal. Patched SHA-256: `3ae3897fc2572945c3aa1acc2acbc37e0360ca9f357609d1064e4dc146435a34`. Preserve these guards and run the queued-withdrawal regression when updating the SDK with the Matomo service. CSP permits the existing collector for connections and image fallback, while JavaScript stays same-origin.

Provisioning is idempotent and touches only the OntoReview property. It requires the existing Matomo maintenance context, not a token exposed to the browser:

```sh
kubectl -n matomo exec -i deployment/matomo -- php < scripts/configure-matomo.php
```

If provisioning a different Matomo instance, update the site ID in `static/analytics.js` from the script's output. Do not copy another product's ID. Reports are available in the private Matomo dashboard by selecting OntoReview.

Automated browsers are excluded. Staff can append `?analytics_test=1` on each origin to save a browser exclusion. `?analytics_test=0` removes the exclusion without granting consent. Localhost is never a production collection origin.

The browser suite uses the real SDK, both Chromium and WebKit, intercepted collection and isolated application fixtures. It covers both domains, redaction, consent, withdrawal across tabs, expiry, blocked storage/SDK, DNT/GPC, deduplication, outcomes and mobile layout. The test-only preview does not open a database:

```sh
PYTHONPATH=src uv run python scripts/analytics-preview.py
# In another terminal, with Playwright available:
PLAYWRIGHT_MODULE=/path/to/node_modules/playwright node scripts/analytics.browser.test.mjs
```

CI runs these tests alongside the service and engine suite. For collector validation, use a temporary Matomo property with the same dimensions/goals and intercepted browser requests retargeted to that property. Verify persisted actions, dimensions, goals and visit continuity, then remove the temporary property. Do not fill the live property with automated test traffic.

References: [Matomo consent](https://developer.matomo.org/guides/tracking-consent), [JavaScript tracker API](https://developer.matomo.org/api-reference/tracking-javascript).
