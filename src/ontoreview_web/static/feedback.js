// Use FeatureHub's supported SDK for its full element and area capture workflow.
if (window.parent === window && !document.getElementById('featurehub-widget')) {
  const script = document.createElement('script')
  script.src = 'https://featurehub.dobriy.ai/widget.js'
  script.dataset.app = 'ontoreview'
  script.dataset.label = 'Feedback'
  script.dataset.context = 'off'
  script.dataset.captureStyles = 'inline'
  script.onload = () => {
    const widget = document.getElementById('featurehub-widget')
    if (!widget?.shadowRoot) return
    widget.style.fontFamily = getComputedStyle(document.body).fontFamily
    const theme = document.createElement('link')
    theme.rel = 'stylesheet'
    theme.href = '/assets/feedback.css'
    theme.onload = () => {
      widget.setAttribute('data-ontoreview-ready', '')
      document.querySelectorAll('[data-featurehub-trigger]').forEach(link => { link.hidden = true })
    }
    // Keep the ordinary link usable if the SDK or its theme cannot load.
    theme.onerror = () => window.FeatureHub?.destroy()
    widget.shadowRoot.append(theme)
  }
  document.body.append(script)
}
