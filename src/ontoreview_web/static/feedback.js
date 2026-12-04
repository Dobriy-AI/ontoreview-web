// FeatureHub owns the form and submissions. OntoReview only hosts the panel.
const hubOrigin = 'https://featurehub.dobriy.ai'
const triggers = [...document.querySelectorAll('[data-featurehub-trigger]')]

if (triggers.length) {
  const dialog = document.createElement('dialog')
  dialog.className = 'feedback-dialog'
  dialog.id = 'ontoreview-feedback'
  dialog.setAttribute('aria-labelledby', 'feedback-title')
  dialog.innerHTML = `
    <div class="feedback-panel">
      <header class="feedback-panel-header">
        <div><h2 id="feedback-title">Help improve OntoReview</h2><p>Share an idea or report a problem.</p></div>
        <button class="feedback-close" type="button" aria-label="Close feedback"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button>
      </header>
      <div class="feedback-frame-wrap">
        <p class="feedback-loading" role="status">Loading feedback form…</p>
        <iframe title="OntoReview feedback form" referrerpolicy="no-referrer" sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads"></iframe>
      </div>
      <footer class="feedback-panel-footer"><a href="${hubOrigin}/p/ontoreview" target="_blank" rel="noopener noreferrer">View feedback board</a><a href="${hubOrigin}/embed/ontoreview" target="_blank" rel="noopener noreferrer">Open form in a new tab</a></footer>
    </div>`
  document.body.append(dialog)
  const frame = dialog.querySelector('iframe')
  const loading = dialog.querySelector('.feedback-loading')
  const closeButton = dialog.querySelector('.feedback-close')
  let opener = null

  const close = () => dialog.close()
  for (const trigger of triggers) {
    trigger.setAttribute('aria-haspopup', 'dialog')
    trigger.setAttribute('aria-controls', dialog.id)
    trigger.setAttribute('aria-expanded', 'false')
    trigger.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
      event.preventDefault()
      opener = trigger
      if (!frame.hasAttribute('src')) {
        loading.hidden = false
        const url = new URL('/embed/ontoreview', hubOrigin)
        url.searchParams.set('origin', location.origin)
        url.searchParams.set('capture', 'off')
        url.searchParams.set('footer', 'host')
        frame.src = url.href
      }
      dialog.showModal()
      document.documentElement.classList.add('feedback-open')
      trigger.setAttribute('aria-expanded', 'true')
      closeButton.focus()
    })
  }
  frame.addEventListener('load', () => { loading.hidden = true })
  closeButton.addEventListener('click', close)
  dialog.addEventListener('click', event => { if (event.target === dialog) close() })
  dialog.addEventListener('close', () => {
    document.documentElement.classList.remove('feedback-open')
    triggers.forEach(trigger => trigger.setAttribute('aria-expanded', 'false'))
    opener?.focus()
  })
  window.addEventListener('message', event => {
    if (event.origin !== hubOrigin || event.source !== frame.contentWindow) return
    if (event.data?.type === 'featurehub:close' && dialog.open) close()
  })
}
