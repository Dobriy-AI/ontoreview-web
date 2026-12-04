# FeatureHub feedback

A Feedback control in the public headers and application page header opens the registered OntoReview form at https://featurehub.dobriy.ai/embed/ontoreview. The public board is https://featurehub.dobriy.ai/p/ontoreview.

The shared local assets `/assets/feedback.js` and `/assets/feedback.css` host the supported FeatureHub iframe inside an accessible native dialog. The form loads on first use and retains its draft when the panel closes. The link still opens the form if JavaScript is unavailable. The panel includes a direct form link for browser or network issues.

Only `https://featurehub.dobriy.ai` is added to the service's `frame-src` policy. Scripts and styles remain restricted to the service origin. Frame messages are accepted only from the expected origin and iframe window. The integration does not pass authentication tokens, account identity or page context. `capture=off` disables host-page capture, context and identity bridging. Visitors can attach their own images in the form.

The board is registered under the existing Dobriy AI FeatureHub organisation, with slug `ontoreview` and application ID `04a51284-9e58-43ed-8f6d-457a46c7f4dc`. It allows `https://ontoreview.net` and `https://ontoreview.org`. Its logo is a WebP rendering of the shared OntoReview SVG. Categories cover the website and documentation, ontology review, versions and comparison, interoperability and terms, and accounts and usability. Submission privacy and optional email subscriptions are controlled by FeatureHub and the visitor.
