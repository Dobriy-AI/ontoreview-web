const track = (...args) => window.OntoReviewAnalytics?.track(...args)
// Preserve application bookmarks created before the homepage was introduced.
const legacyView = location.hash.slice(1).split('/')[0]
if (['build', 'issues', 'history', 'compare', 'interoperability', 'terms', 'settings', 'about', 'help'].includes(legacyView)) {
  location.replace('/app' + location.hash)
}


const findings = [
  { title: 'Term without a label', severity: 'error', terms: ['Document', 'Report'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'A readable label helps people recognise and use a term.' },
  { title: 'No license declared', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'Declare the licence so others can understand the conditions for reuse.' },
  { title: 'Ontology has no description', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, ROBOT', explanation: 'Describe the purpose and scope of the ontology.' },
  { title: 'Ontology has no title', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, ROBOT', explanation: 'Add a title to identify the ontology for its readers.' },
  { title: 'Term without a definition', severity: 'warning', terms: ['Document', 'Report'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'Definitions make the intended meaning of each term explicit.' },
  { title: 'No creators', severity: 'warning', terms: [], tools: 'OntoReview', explanation: 'Credit the people or organisations responsible for the ontology.' },
  { title: 'Possible re-definition of a standard term', severity: 'info', terms: ['Document', 'Report'], tools: 'OntoReview', explanation: 'Compare these terms with existing ones such as foaf:Document. Reuse an existing term if its meaning matches.' },
  { title: 'No version information', severity: 'info', terms: [], tools: 'OntoReview', explanation: 'A version identifier makes it easier to distinguish releases.' }
]
const labels = { error: 'Error', warning: 'Warning', info: 'Info' }
const findingsRoot = document.querySelector('#sample-findings')
for (const [index, finding] of findings.entries()) {
  const details = document.createElement('details')
  details.className = 'finding'
  details.dataset.severity = finding.severity
  if (index === 0) details.open = true
  const summary = document.createElement('summary')
  const severity = document.createElement('span')
  severity.className = `severity ${finding.severity}`
  severity.textContent = labels[finding.severity]
  const title = document.createElement('span')
  title.textContent = finding.title
  const chevron = document.createElement('span')
  chevron.className = 'finding-chevron'
  chevron.setAttribute('aria-hidden', 'true')
  summary.append(severity, title, chevron)
  const content = document.createElement('div')
  content.className = 'finding-content'
  content.textContent = finding.explanation
  for (const term of finding.terms) {
    const text = document.createElement('span')
    text.className = 'term'
    text.textContent = term === 'Ontology' ? 'https://example.org/ontology/' : `ex:${term}`
    content.append(text)
  }
  const provenance = document.createElement('span')
  provenance.className = 'detected-by'
  provenance.textContent = `Found by ${finding.tools}`
  content.append(provenance)
  details.append(summary, content)
  findingsRoot.append(details)
}
document.querySelectorAll('[data-filter]').forEach(button => {
  button.addEventListener('click', () => {
    const filter = button.dataset.filter
    track('sample-filter', filter)
    document.querySelectorAll('[data-filter]').forEach(other => other.setAttribute('aria-pressed', String(other === button)))
    let visible = 0
    findingsRoot.querySelectorAll('.finding').forEach(finding => {
      finding.hidden = filter !== 'all' && finding.dataset.severity !== filter
      if (!finding.hidden) visible++
    })
    document.querySelector('#filter-status').textContent = `${visible} ${visible === 1 ? 'finding' : 'findings'}`
  })
})

const features = {
  repair: { image: '/landing/assets/repair.png', alt: 'The local OntoReview application showing an AI-drafted definition, the proposed Turtle change and its impact.', description: 'Review suggested fixes and AI-drafted definitions before accepting them. Changes are written to a new version, with a record of what changed.' },
  documentation: { image: '/landing/assets/documentation.png', alt: 'Generated documentation for the SOSA ontology, with an overview, term navigation, quality report and downloadable formats.', description: 'Generate searchable documentation with term definitions, quality reports and provenance. Export a self-contained website, Markdown or MyST.' },
  compare: { image: '/landing/assets/compare.png', alt: 'The local OntoReview version comparison report showing changes between two ontology versions.', description: 'Compare ontology versions and inspect additions, removals and changed terms. Keep the evolution of your knowledge model visible.' }
}
const featureTabs = [...document.querySelectorAll('[data-feature]')]
const selectFeature = (tab, focus = false) => {
  featureTabs.forEach(other => {
    const selected = other === tab
    other.setAttribute('aria-selected', String(selected))
    other.tabIndex = selected ? 0 : -1
  })
  const feature = features[tab.dataset.feature]
  track('toolkit-tab', tab.dataset.feature)
  const img = document.querySelector('#toolkit-image')
  img.src = feature.image
  img.alt = feature.alt
  const panel = document.querySelector('#toolkit-panel')
  panel.setAttribute('aria-labelledby', tab.id)
  panel.dataset.active = tab.dataset.feature
  document.querySelector('#toolkit-description').textContent = feature.description
  if (focus) tab.focus()
}
featureTabs.forEach((tab, index) => {
  tab.addEventListener('click', () => selectFeature(tab))
  tab.addEventListener('keydown', event => {
    let next
    if (event.key === 'ArrowRight') next = (index + 1) % featureTabs.length
    if (event.key === 'ArrowLeft') next = (index - 1 + featureTabs.length) % featureTabs.length
    if (event.key === 'Home') next = 0
    if (event.key === 'End') next = featureTabs.length - 1
    if (next !== undefined) {
      event.preventDefault()
      selectFeature(featureTabs[next], true)
    }
  })
})

document.querySelector('#copy-command').addEventListener('click', async () => {
  const text = document.querySelector('#install-command').textContent
  const status = document.querySelector('#copy-status')
  try {
    await navigator.clipboard.writeText(text)
    status.textContent = 'Copied'
    track('command-copy', 'success')
  } catch {
    const range = document.createRange()
    range.selectNodeContents(document.querySelector('#install-command'))
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
    status.textContent = 'Select and copy the command'
    track('command-copy', 'manual')
  }
})

const dialog = document.querySelector('#image-dialog')
document.querySelectorAll('[data-image]').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelector('#dialog-image').src = button.dataset.image
    document.querySelector('#dialog-image').alt = button.dataset.caption
    document.querySelector('#image-dialog-caption').textContent = button.dataset.caption
    dialog.showModal()
  })
})
document.querySelector('#close-dialog').addEventListener('click', () => dialog.close())
dialog.addEventListener('click', event => {
  if (event.target === dialog) {
    const rect = dialog.getBoundingClientRect()
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close()
  }
})

// Keep the walkthrough in the product window and load YouTube only on request.
const heroMedia = document.querySelector('#hero-media')
const playVideo = heroMedia.querySelector('.hero-video-play')
const fitVideo = document.querySelector('.hero-video-fit')
const expandScreenshot = document.querySelector('.window-controls [data-image]')
const productTitle = document.querySelector('.window-title')
const videoExternal = document.querySelector('.hero-video-external')
const stopVideo = () => {
  track('video-close', 'walkthrough')
  heroMedia.querySelector('iframe')?.remove()
  heroMedia.classList.remove('is-playing', 'show-full-player')
  fitVideo.hidden = true
  fitVideo.setAttribute('aria-pressed', 'false')
  expandScreenshot.hidden = false
  playVideo.hidden = false
  productTitle.hidden = false
  videoExternal.hidden = true
  playVideo.focus()
}
playVideo.addEventListener('click', () => {
  track('video-open', 'walkthrough')
  const player = document.createElement('iframe')
  player.title = 'OntoReview walkthrough by Tek Raj Chhetri'
  player.src = 'https://www.youtube-nocookie.com/embed/WxV6-ko2W1E?autoplay=1&rel=0&playsinline=1'
  player.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen'
  player.referrerPolicy = 'strict-origin-when-cross-origin'
  player.allowFullscreen = true
  heroMedia.classList.add('is-playing')
  heroMedia.append(player)
  playVideo.hidden = true
  fitVideo.hidden = false
  expandScreenshot.hidden = true
  productTitle.hidden = true
  videoExternal.hidden = false
  player.focus()
})
fitVideo.addEventListener('click', () => {
  const full = heroMedia.classList.toggle('show-full-player')
  track('video-fit', full ? 'full' : 'fill')
  fitVideo.setAttribute('aria-pressed', String(full))
  fitVideo.setAttribute('aria-label', full ? 'Fill the frame with the video' : 'Show full video player and controls')
  fitVideo.title = full ? 'Fill the frame' : 'Show full player and controls'
})
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && heroMedia.classList.contains('is-playing')) stopVideo()
})

// The community strip remains commented out until its planned launch.
document.querySelector('.stripe-toggle')?.addEventListener('click', event => {
  const button = event.currentTarget
  const stripe = button.closest('.community-stripe')
  const paused = stripe.classList.toggle('is-paused')
  button.setAttribute('aria-pressed', String(paused))
  button.setAttribute('aria-label', paused ? 'Resume organisation logos' : 'Pause organisation logos')
  button.textContent = paused ? 'Resume' : 'Pause'
})
