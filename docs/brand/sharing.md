# Link previews and browser icons

The homepage, About, Imprint and application provide canonical URLs, Open Graph
metadata and X large-image card metadata in their original HTML. Crawlers do not
need JavaScript, cookies or a login. The primary domain is `ontoreview.net`, including
when a link is shared from `ontoreview.org`. Application previews describe the public
application and never include private reports or workspace information.

The 1200 by 630 PNG uses the local HK fonts and the actual OntoReview mark. Its
editable source is [link-preview.html](link-preview.html). To regenerate it and
the SVG, multi-size ICO, 96px PNG and 180px Apple touch icon:

```sh
node scripts/generate-sharing-assets.mjs
```

The renderer requires Playwright with Chromium installed. `PLAYWRIGHT_MODULE` can
point to an existing Playwright package. Regenerate the underlying logo first with
`scripts/generate-brand.py` when its geometry changes.

When changing artwork, update `VERSION` in the renderer and its references in all
four HTML heads, the fallback routes in `app.py` and the metadata tests. Versioned
filenames refresh icon and preview-image caches. Keep earlier published versions
available for previously shared links. `/favicon.ico`, `/apple-touch-icon.png`,
`/presentation/favicon.svg` and the original SVG URL also serve the current brand.

Browser bookmarks, search results and social platforms control their own refresh
schedule. A website cannot force an immediate refresh of an already cached post or
an installed home-screen icon. Platform inspection tools can request a rescrape
where supported. Avoid changing these stable URLs on every ordinary page visit.

Validate with `pytest tests/test_sharing.py tests/test_landing.py`, then check live
HTML and asset responses using crawler user agents on both domains after deployment.
