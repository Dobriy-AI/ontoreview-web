import {createWorkspacePicker} from './workspace-picker.js'

const element = id => document.getElementById(id)
let currentWorkspace = ''
let maxBytes = 0
let loadGeneration = 0
let historyTimer
const workspacePicker = createWorkspacePicker(document.querySelector('.workspace-picker'), workspace => {
  currentWorkspace = workspace.id
  feedback('')
  loadHistory()
})

function feedback(message) { element('feedback').textContent = message }
async function api(path, options = {}) {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : 'The request could not be completed')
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
    const data = await api(`/api/workspaces/${workspace}/jobs`)
    if (generation !== loadGeneration) return
    element('jobs').replaceChildren()
    element('empty').hidden = data.jobs.length !== 0
    for (const job of data.jobs) {
      const row = document.createElement('tr')
      cell(row, job.original_name)
      cell(row, job.state).className = 'status'
      cell(row, new Date(job.created_at).toLocaleString())
      cell(row, job.summary ? String(job.summary.raw_findings ?? '') : '')
      const links = cell(row, '')
      for (const kind of job.state === 'completed' ? ['input', 'result'] : job.source_sha256 ? ['input'] : []) {
        const link = document.createElement('a')
        link.href = `/api/workspaces/${workspace}/jobs/${job.id}/download/${kind}`
        link.textContent = kind === 'input' ? 'Ontology' : 'JSON result'
        links.append(link)
      }
      const actions = cell(row, '')
      if (!['running', 'uploading'].includes(job.state)) {
        const button = document.createElement('button')
        button.className = 'or-button'
        button.textContent = 'Delete'
        button.onclick = async () => {
          if (!confirm(`Delete ${job.original_name} and its assessment files?`)) return
          try {
            await api(`/api/workspaces/${workspace}/jobs/${job.id}`, {method: 'DELETE'})
            feedback('Assessment deleted')
            await loadHistory()
          } catch (error) { feedback(error.message) }
        }
        actions.append(button)
      }
      element('jobs').append(row)
    }
    if (data.jobs.some(job => ['uploading', 'queued', 'running', 'deleting'].includes(job.state))) {
      historyTimer = setTimeout(loadHistory, 3000)
    }
  } catch (error) { if (generation === loadGeneration) feedback(error.message) }
}
element('refresh').onclick = loadHistory
element('signout').onclick = async () => { await fetch('/auth/logout', {method: 'POST'}); location.assign('/') }
element('upload-form').onsubmit = async event => {
  event.preventDefault()
  const file = element('ontology').files[0]
  if (!file) return
  if (file.size > maxBytes) { feedback('Ontology exceeds the upload limit'); return }
  element('upload-button').disabled = true
  feedback('Uploading ontology')
  try {
    await api(`/api/workspaces/${currentWorkspace}/jobs?filename=${encodeURIComponent(file.name)}`, {
      method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: file
    })
    feedback('Ontology stored. Assessment queued.')
    element('upload-form').reset()
    location.hash = 'history'
    await loadHistory()
  } catch (error) { feedback(error.message) }
  finally { element('upload-button').disabled = false }
}
async function start() {
  const config = await api('/api/config')
  element('environment').textContent = config.environment
  maxBytes = config.max_upload_bytes
  element('upload-limit').textContent = `Maximum file size: ${Math.round(maxBytes / 1024 / 1024)} MiB`
  if (!config.login_configured) {
    feedback('Account connection is being configured. Assessments require sign-in.')
    for (const link of document.querySelectorAll('a[href="/auth/login"]')) {
      link.removeAttribute('href')
      link.setAttribute('aria-disabled', 'true')
      link.setAttribute('role', 'link')
    }
  }
  const response = await fetch('/api/me')
  if (response.status === 401) return
  if (!response.ok) throw new Error('Your workspace could not be loaded')
  const data = await response.json()
  element('welcome').hidden = true
  element('signin').hidden = true
  element('account-name').hidden = false
  element('account-name').textContent = data.user.name
  element('signout').hidden = false
  element('assessment-controls').disabled = false
  element('upload-button').disabled = false
  element('result-placeholder').hidden = false
  element('empty').textContent = 'Your assessments will appear here.'
  workspacePicker.setOptions(data.workspaces)
  currentWorkspace = data.workspaces[0]?.id ?? ''
  if (!data.organisations_configured) element('organisation-status').textContent = 'Shared organisations are being connected.'
  await loadHistory()
}
function showView() {
  const history = location.hash === '#history'
  element('build-view').hidden = history
  element('history-panel').hidden = !history
  element('upload-button').hidden = history
  element('page-title').textContent = history ? 'Run history' : 'New build'
  element('page-subtitle').textContent = history ? 'Previous assessments and their results.' : 'Pick an ontology, choose what to produce, run.'
  for (const [id, active] of [['nav-build', !history], ['nav-history', history]]) {
    element(id).classList.toggle('or-active', active)
    if (active) element(id).setAttribute('aria-current', 'page')
    else element(id).removeAttribute('aria-current')
  }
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
window.addEventListener('hashchange', showView)
for (const link of element('navigation').querySelectorAll('a[href^="#"]')) link.addEventListener('click', closeMenu)
window.matchMedia('(min-width: 901px)').addEventListener('change', event => { if (event.matches) closeMenu() })
showView()
start().catch(error => feedback(error.message))
