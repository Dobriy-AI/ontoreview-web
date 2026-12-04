// Preserve application bookmarks created before the homepage was introduced.
const legacyView = location.hash.slice(1).split('/')[0]
if (['build', 'issues', 'history', 'compare', 'interoperability', 'terms', 'settings', 'about', 'help'].includes(legacyView)) {
  location.replace('/app' + location.hash)
}

const menuButton = document.querySelector('.menu-toggle')
const navigation = document.querySelector('#navigation')
const closeMenu = () => {
  menuButton.setAttribute('aria-expanded', 'false')
  menuButton.setAttribute('aria-label', 'Open navigation')
  navigation.classList.remove('open')
}
menuButton.addEventListener('click', () => {
  const open = menuButton.getAttribute('aria-expanded') !== 'true'
  menuButton.setAttribute('aria-expanded', String(open))
  menuButton.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation')
  navigation.classList.toggle('open', open)
})
navigation.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu))
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && navigation.classList.contains('open')) {
    closeMenu()
    menuButton.focus()
  }
})
document.addEventListener('click', event => {
  if (!event.target.closest('.header')) closeMenu()
})
const header = document.querySelector('.header')
const updateHeader = () => header.classList.toggle('scrolled', window.scrollY > 10)
window.addEventListener('scroll', updateHeader, { passive: true })
updateHeader()

const findings = [
  { title: 'Term without a label', severity: 'error', terms: ['Document', 'Report'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'A readable label helps people recognise and use a term.' },
  { title: 'No license declared', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'Declare the licence so others can understand the conditions for reuse.' },
  { title: 'Ontology has no description', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, ROBOT', explanation: 'Describe the purpose and scope of the ontology.' },
  { title: 'Ontology has no title', severity: 'error', terms: ['Ontology'], tools: 'OntoReview, ROBOT', explanation: 'Add a title to identify the ontology for its readers.' },
  { title: 'Term without a definition', severity: 'warning', terms: ['Document', 'Report'], tools: 'OntoReview, OntoCheck, ROBOT', explanation: 'Definitions make the intended meaning of each term explicit.' },
  { title: 'No creators', severity: 'warning', terms: [], tools: 'OntoReview', explanation: 'Credit the people or organisations responsible for the ontology.' },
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
  } catch {
    const range = document.createRange()
    range.selectNodeContents(document.querySelector('#install-command'))
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
    status.textContent = 'Select and copy the command'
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
