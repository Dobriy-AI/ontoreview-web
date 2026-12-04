// Use FeatureHub's supported SDK for its full element and area capture workflow.
if (window.parent === window && !document.getElementById('featurehub-widget')) {
  const script = document.createElement('script')
  script.src = 'https://featurehub.dobriy.ai/widget.js'
  script.dataset.app = 'ontoreview'
  script.dataset.label = 'Feedback'
  script.dataset.context = 'off'
  script.onload = () => {
    const widget = document.getElementById('featurehub-widget')
    if (!widget?.shadowRoot) return
    widget.style.fontFamily = 'HK, Arial, sans-serif'
    // The SDK's opener is inside a shadow root. Restore focus to the actual tab.
    const panel = widget.shadowRoot.querySelector('dialog')
    panel.addEventListener('close', () => {
      if (!panel.open && !widget.shadowRoot.querySelector('.pick')) {
        widget.shadowRoot.querySelector('.tab').focus()
      }
    })
    // Safari can keep keyboard focus inside the hidden form after an upload.
    // Focus the capture overlay so its Escape handler receives keyboard events.
    new MutationObserver(() => {
      const picker = widget.shadowRoot.querySelector('.pick')
      if (picker) picker.tabIndex = -1
      if (picker && widget.shadowRoot.activeElement !== picker) picker.focus({ preventScroll: true })
    }).observe(widget.shadowRoot, { childList: true })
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
