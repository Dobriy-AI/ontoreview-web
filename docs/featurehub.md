# FeatureHub feedback

A cobalt-blue Feedback tab on the right of the website and application opens the registered OntoReview form at https://featurehub.dobriy.ai/embed/ontoreview. The public board is https://featurehub.dobriy.ai/p/ontoreview.

The shared local assets `/assets/feedback.js` and `/assets/feedback.css` load and theme the official FeatureHub SDK, following the integration used by bkg.ai.wu.ac.at. Its native dialog opens from the right and retains drafts when closed. The form loads on first use. A fixed link remains usable if JavaScript, the SDK or its theme is unavailable.

The complete SDK workflow includes element selection, rectangular area selection, image attachments and optional titles. Selected captures are previewed before submission. The SDK masks form fields, editable content, frames and elements marked `data-featurehub-private`. The account area is marked private. No account identity or authentication token is sent, and `data-context="off"` limits page context to the origin. Selection geometry and the selected element's generated selector accompany a capture. The capture clone loads the original local stylesheets, preserving relative font and image URLs.

CSP permits the exact FeatureHub widget script URL, connections and frames from the FeatureHub origin, and data/blob image previews. Same-origin frames, same-origin base URLs and inline styles are required by the SDK's capture renderer and shadow-root controls. Inline scripts and eval remain prohibited. The SDK checks both message origin and iframe source. The remote SDK is trusted executable code, as in FeatureHub's standard integration.

The board is registered under the existing Dobriy AI FeatureHub organisation, with slug `ontoreview` and application ID `04a51284-9e58-43ed-8f6d-457a46c7f4dc`. It allows `https://ontoreview.net` and `https://ontoreview.org`. Its logo is a WebP rendering of the shared OntoReview SVG. Categories cover the website and documentation, ontology review, versions and comparison, interoperability and terms, and accounts and usability. Submission privacy and optional email subscriptions are controlled by FeatureHub and the visitor.
