import {publishLinks} from './publish-links.js'
import {createWorkspacePicker} from './workspace-picker.js'
import {createBuild, outputName} from './build.js'
import {projectType,revisedProject} from './source-picker.js'
import {createReviews, views} from './reviews.js'

const track = (...args) => window.OntoReviewAnalytics?.track(...args)
// Only observe runs submitted in this document with consent. Historical reports
// and repeated polling never count as new completions. No identifiers leave here.
const measuredRuns = new Map()
window.addEventListener('ontoreview-analytics-change', event => { if (!event.detail.accepted) measuredRuns.clear() })
function rememberRun(job) {
  if (window.OntoReviewAnalytics?.isEnabled()) measuredRuns.set(job.id, {profile: job.profile, started: performance.now()})
}
const errorReason = status => status === 429 ? 'rate-limit' : status === 401 ? 'session' : status >= 500 ? 'server' : status >= 400 ? 'validation' : 'unknown'

const element = id => document.getElementById(id)
let currentWorkspace = ''
let maxBytes = 0
let loadGeneration = 0
let historyTimer
let historyPages = 1
let jobs = []
let queuedNoticeId = null
let serviceConfig = {}
let isGuest = false
let workspaceReady = false
let workspaceMeasured = false
function measureWorkspace() {
  if (workspaceReady && !workspaceMeasured && window.OntoReviewAnalytics?.isEnabled()) {
    workspaceMeasured = true
    track('workspace-ready', isGuest ? 'guest' : 'account')
  }
}
window.addEventListener('ontoreview-analytics-ready', measureWorkspace)
try {
  const savedHash = sessionStorage.getItem('ontoreview-return-hash')
  sessionStorage.removeItem('ontoreview-return-hash')
  if (!location.hash && savedHash && /^#[a-z]+(?:\/[a-f0-9-]+)?$/.test(savedHash)) location.hash = savedHash
} catch { /* Optional navigation restoration. */ }
const build = createBuild()
const reviews = createReviews({build, root: element('review-view'), api, workspace: () => currentWorkspace,
  feedback, runAnalysis, recheck, config: () => serviceConfig})
let workspaces = []
const workspacePicker = createWorkspacePicker(document.querySelector('.workspace-picker'), async workspace => {
  if (!await reviews.flush()) {
    workspacePicker.setOptions(workspaces,currentWorkspace)
    return
  }
  track('workspace-change', 'workspace')
  currentWorkspace = workspace.id
  if (route()[0] === 'issues') {
    lastRoute = '#issues'
    history.replaceState(null,'',lastRoute)
  }
  historyPages = 1
  jobs = []
  reviews.reset()
  element('jobs').replaceChildren()
  element('empty').hidden = false
  element('empty').textContent = 'Loading this workspace…'
  build.reset()
  build.history([])
  feedback('')
  renderReview()
  loadHistory()
})

function route() { return location.hash.slice(1).split('/') }
function renderReview() { const [view, id] = route(); reviews.render(view, jobs, id).catch(error => feedback(error.message)) }
async function runAnalysis(body) {
  const workspace = currentWorkspace
  track('assessment-start', body.profile)
  const job = await api(`/api/workspaces/${currentWorkspace}/analyses`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  })
  if (currentWorkspace !== workspace) return
  track('assessment-queued', body.profile)
  rememberRun(job)
  feedback('Analysis queued. The result will appear here when it is ready.', job.id)
  location.hash = `${body.profile === 'rules' ? 'issues' : body.profile}/${job.id}`
  await loadHistory()
}

function feedback(message, queuedJobId = null) {
  queuedNoticeId = queuedJobId
  element('feedback').textContent = message
}
async function api(path, options = {}) {
  let response
  try { response = await fetch(path, options) } catch (error) { track('api-error', 'network'); throw error }
  if (response.status === 401) {
    track('api-error', 'session')
    location.replace('/auth?reason=expired' + location.hash)
    throw new Error('Your session has ended')
  }
  if (!response.ok) {
    track('api-error', errorReason(response.status))
    const body = await response.json().catch(() => ({}))
    const message = typeof body.detail === 'string' ? body.detail : 'The request could not be completed'
    throw Object.assign(new Error(message),{status:response.status})
  }
  return response.status === 204 ? null : response.json()
}
function cell(row, value) {
  const td = document.createElement('td')
  td.textContent = value
  row.append(td)
  return td
}
async function loadHistory() {
  clearTimeout(historyTimer)
  if (!currentWorkspace) return
  const generation = ++loadGeneration
  const workspace = currentWorkspace
  try {
    const path = `/api/workspaces/${workspace}/jobs`
    const data = await api(path)
    if (generation !== loadGeneration) return
    let hasMore = data.jobs.length === 50
    for (let page = 1; page < historyPages && hasMore; page++) {
      const cursor = encodeURIComponent(data.jobs.at(-1).created_at)
      const older = await api(path + '?before=' + cursor)
      if (generation !== loadGeneration) return
      data.jobs.push(...older.jobs)
      hasMore = older.jobs.length === 50
    }
    element('older-runs').hidden = !hasMore
    const changed = JSON.stringify(jobs) !== JSON.stringify(data.jobs)
    jobs = data.jobs
    // Only retire the notice for this submission. Later errors and other feedback stay visible.
    if (queuedNoticeId && !jobs.some(job => job.id === queuedNoticeId && job.state === 'queued')) {
      feedback('')
    }
    for (const job of jobs) {
      const measured = measuredRuns.get(job.id)
      if (measured && ['completed', 'failed'].includes(job.state)) {
        measuredRuns.delete(job.id)
        track('assessment-' + job.state, measured.profile)
        track('assessment-seconds', measured.profile, (performance.now() - measured.started) / 1000)
      }
    }
    element('jobs').replaceChildren()
    element('empty').hidden = data.jobs.length !== 0
    for (const job of data.jobs) {
      const row = document.createElement('tr')
      cell(row, job.profile === 'rules' ? job.original_name + (job.output && job.output !== 'check' ? ' — ' + outputName(job.output) : '') : job.profile === 'compare' ? 'Version comparison' : ({si:'Scientific interoperability',cdi:'Cross-domain interoperability'}[job.summary?.scoring] || 'Reference alignment'))
      cell(row, job.state).className = 'status'
      cell(row, new Date(job.created_at).toLocaleString())
      cell(row, job.summary ? job.profile === 'compare' ? `${job.summary.added} added, ${job.summary.removed} removed, ${job.summary.modified} modified` :
        job.profile === 'interoperability' ? `${job.summary.n_aligned_entities} aligned entities` : String(job.summary.raw_findings ?? '') : '')
      const links = cell(row, '')
      for (const kind of job.state === 'completed' ? ['input', 'result'] : job.source_sha256 ? ['input'] : []) {
        const link = document.createElement('a')
        link.href = `/api/workspaces/${workspace}/jobs/${job.id}/download/${kind}`
        link.textContent = kind === 'input' ? job.profile === 'rules' ? (/\.zip$/i.test(job.original_name) ? 'Project ZIP' : 'Ontology') : 'Input snapshot' : 'JSON result'
        links.append(link)
      }
      const actions = cell(row, '')
      const reviewLink = document.createElement('a')
      reviewLink.href = `#${job.profile === 'rules' ? 'issues' : job.profile}/${job.id}`
      reviewLink.textContent = job.review_in_progress ? 'Resume review' : job.state === 'completed' ? 'Open report' : 'View run'
      actions.append(reviewLink)
      if (job.state === 'completed' && job.output === 'site' && job.summary?.website_ready !== false) {
        publishLinks(workspace,job,actions)
      }
      if (!['running', 'uploading'].includes(job.state)) {
        const button = document.createElement('button')
        button.className = 'or-button'
        button.textContent = 'Delete'
        button.onclick = async () => {
          if (!confirm(`Delete ${job.original_name} and its assessment files?`)) return
          try {
            await api(`/api/workspaces/${workspace}/jobs/${job.id}`, {method: 'DELETE'})
            track('assessment-deleted', 'assessment')
            feedback('Assessment deleted')
            await loadHistory()
          } catch (error) { feedback(error.message) }
        }
        actions.append(button)
      }
      element('jobs').append(row)
    }
    build.history(jobs)
    if (changed) renderReview()
    if (data.jobs.some(job => ['uploading', 'queued', 'running', 'deleting'].includes(job.state))) {
      historyTimer = setTimeout(loadHistory, 3000)
    }
  } catch (error) { if (generation === loadGeneration) feedback(error.message) }
}
element('refresh').onclick = loadHistory
window.addEventListener('focus', () => {
  if (jobs.some(job => job.output === 'site') && !reviews.dirty()) loadHistory()
})
element('older-runs').onclick = () => { historyPages++; loadHistory() }
element('signout').onclick = async () => {
  if (isGuest && !confirm('End this guest session? You will lose access to its progress and results. Download your results or sign in to keep them first.')) return
  if (!await reviews.flush() && !confirm('Sign out and discard unsaved changes in this tab?')) return
  reviews.reset()
  const response = await fetch('/auth/logout', {method: 'POST'})
  if (response.ok) location.assign('/')
  else feedback('Your session could not be ended. Please try again.')
}
element('upload-form').onsubmit = async event => {
  event.preventDefault()
  const options = build.options()
  const savedId = build.savedId()
  if (savedId) {
    build.busy(true)
    try { await runAnalysis({profile:'rules', source_job_id:savedId, options:{build:options}}) }
    catch (error) { feedback(error.message) }
    finally { build.busy(false) }
    return
  }
  const workspace = currentWorkspace
  build.busy(true)
  try {
    const file = await build.selectedFile()
    if (workspace === currentWorkspace && file) await upload(file, options)
  } catch (error) {
    if (workspace === currentWorkspace) feedback(error.message)
  } finally { build.busy(false) }
}
async function recheck(job, web) {
  const workspace = currentWorkspace
  const index = web.artifacts.findIndex(a => a.name === web.revision.name)
  const response = await fetch('/api/workspaces/' + workspace + '/jobs/' + job.id + '/artifacts/' + index)
  if (!response.ok) throw new Error('The revised copy could not be loaded.')
  const data = await response.blob()
  if (workspace !== currentWorkspace) return
  const file = web.project ? await revisedProject(data,web.project,maxBytes) : new File([data], web.revision.name)
  if (workspace !== currentWorkspace) return
  await upload(file, {...web.options,output:'check'})
}
async function upload(file, options) {
  const workspace = currentWorkspace
  if (!file) return
  if (file.size > maxBytes) { track('form-error', 'validation'); feedback('Ontology exceeds the upload limit'); return }
  build.busy(true)
  feedback('Uploading ontology')
  track('assessment-start', 'rules')
  try {
    const job = await api(`/api/workspaces/${currentWorkspace}/jobs?filename=${encodeURIComponent(file.name)}`, {
      method: 'POST', headers: {'Content-Type': 'application/octet-stream', 'X-OntoReview-Options': JSON.stringify(options),
        ...(file.type === projectType ? {'X-OntoReview-Project':'1'} : {})}, body: file
    })
    if (currentWorkspace !== workspace) return
    track('assessment-queued', 'rules')
    rememberRun(job)
    feedback('Ontology stored. Assessment queued.', job.id)
    build.reset()
    location.hash = `issues/${job.id}`
    await loadHistory()
  } catch (error) { feedback(error.message) }
  finally { build.busy(false) }
}
async function start() {
  const config = await api('/api/config')
  serviceConfig = config
  element('environment').textContent = config.environment
  maxBytes = config.max_upload_bytes
  element('upload-limit').textContent = `Up to ${Math.round(maxBytes / 1024 / 1024)} MiB per ontology or selected project, including its manifest. ZIP files open in your browser.`
  if (!config.login_configured) {
    for (const link of document.querySelectorAll('a[href="/auth"]')) {
      link.removeAttribute('href')
      link.setAttribute('aria-disabled', 'true')
      link.setAttribute('role', 'link')
    }
  }
  renderReview()
  const response = await fetch('/api/me')
  if (response.status === 401) { location.replace('/auth?reason=expired' + location.hash); return }
  if (!response.ok) throw new Error('Your workspace could not be loaded')
  const data = await response.json()
  element('welcome').hidden = true
  isGuest = data.user.is_guest
  serviceConfig.isGuest = isGuest
  workspaceReady = true
  measureWorkspace()
  element('signin').hidden = !isGuest
  if (isGuest) {
    element('guest-notice').hidden = false
    const expires = new Date(data.expires_at).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'})
    element('guest-expiry').textContent = `Temporary results, available in this browser until ${expires}. Download them or sign in before then. Clearing cookies or ending this session removes access.`
    element('signout').textContent = 'End guest session'
    element('organisation-status').textContent = 'Temporary, private to this browser. Sign in for saved and shared workspaces.'
    element('empty').textContent = 'Your temporary assessments will appear here.'
  }
  element('account-name').hidden = false
  element('account-name').textContent = data.user.name
  element('signout').hidden = false
  build.init(await api('/api/build-options').catch(() => {
    feedback('Rule settings are unavailable. Reload the page to try again.')
    return {}
  }), maxBytes)
  build.busy(false)
  if (!isGuest) element('empty').textContent = 'Your assessments will appear here.'
  workspaces = data.workspaces
  workspacePicker.setOptions(workspaces)
  currentWorkspace = data.workspaces[0]?.id ?? ''
  if (!isGuest && !data.organisations_configured) element('organisation-status').textContent = 'Shared organisations are being connected.'
  renderReview()
  await loadHistory()
}
let lastRoute = location.hash
async function showView() {
  const next = location.hash
  if (reviews.dirty() && !await reviews.flush()) {
    history.replaceState(null,'',lastRoute || '#issues')
    document.querySelector('.review-progress')?.scrollIntoView({block:'center'})
    return
  }
  if (next !== location.hash) return
  lastRoute = next
  const page = route()[0]
  const view = page === 'history' || views[page] ? page : 'build'
  element('build-view').hidden = view !== 'build'
  element('history-panel').hidden = view !== 'history'
  element('review-view').hidden = !views[view]
  element('upload-button').hidden = view !== 'build'
  const titles = views[view] || (view === 'history' ? ['Run history', 'Previous assessments and their results.'] : ['New build', 'Pick an ontology, choose what to produce, run.'])
  element('page-title').textContent = titles[0]
  element('page-subtitle').textContent = titles[1]
  for (const link of document.querySelectorAll('nav .or-nav')) {
    const active = link.id === `nav-${view}`
    link.classList.toggle('or-active', active)
    if (active) link.setAttribute('aria-current', 'page')
    else link.removeAttribute('aria-current')
  }
  renderReview()
  if (view === 'history') loadHistory()
  closeMenu()
}
function closeMenu() {
  workspacePicker.close()
  document.querySelector('.service-shell').classList.remove('menu-open')
  element('menu-toggle').setAttribute('aria-expanded', 'false')
  element('main').inert = false
  element('navigation').removeAttribute('role')
  element('navigation').removeAttribute('aria-modal')
}
element('menu-close').onclick = () => { closeMenu(); element('menu-toggle').focus() }
element('menu-toggle').onclick = () => {
  document.querySelector('.service-shell').classList.add('menu-open')
  element('menu-toggle').setAttribute('aria-expanded', 'true')
  element('main').inert = true
  element('navigation').setAttribute('role', 'dialog')
  element('navigation').setAttribute('aria-modal', 'true')
  element('menu-close').focus()
}
document.addEventListener('keydown', event => {
  if (!document.querySelector('.service-shell').classList.contains('menu-open')) return
  if (event.key === 'Escape') { closeMenu(); element('menu-toggle').focus() }
  if (event.key === 'Tab') {
    const controls = [...element('navigation').querySelectorAll('a[href],button:not(:disabled),select:not(:disabled)')].filter(node => !node.hidden && node.getClientRects().length)
    const first = controls[0], last = controls.at(-1)
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }
})
document.addEventListener('click', event => {
  if (document.querySelector('.service-shell').classList.contains('menu-open') &&
      !element('navigation').contains(event.target) && !element('menu-toggle').contains(event.target)) closeMenu()
})
document.addEventListener('click',async event => {
  const link = event.target.closest('a[href]')
  if (!link || link.target || link.hasAttribute('download') || !reviews.dirty() ||
      link.getAttribute('href').startsWith('#') || event.defaultPrevented || event.metaKey || event.ctrlKey) return
  event.preventDefault()
  if (await reviews.flush()) location.assign(link.href)
})
window.addEventListener('hashchange', showView)
for (const link of element('navigation').querySelectorAll('a[href^="#"]')) link.addEventListener('click', closeMenu)
window.matchMedia('(min-width: 901px)').addEventListener('change', event => { if (event.matches) closeMenu() })
showView()
start().catch(error => feedback(error.message))
