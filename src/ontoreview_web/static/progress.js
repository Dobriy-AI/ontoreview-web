import {node} from './build.js'

// Send only changed rows, in order. Never put reviewer content in browser storage.
export function reviewProgress(saved, write, reload) {
  let version = saved.version
  const pending = new Map()
  let timer, saving, conflict = false
  const bar = node('div','','review-progress tool-actions')
  const status = node('span',saved.finished ? 'Revised copy saved' : saved.last ? 'Saved' : 'Changes save automatically')
  status.setAttribute('role','status')
  const retry = node('button','Retry','or-button')
  const refresh = node('button','Load saved review','or-button')
  retry.hidden = refresh.hidden = true
  retry.onclick = () => flush()
  refresh.onclick = () => {
    if (!confirm('Discard the unsaved changes in this tab and reopen the saved review?')) return
    pending.clear()
    reload()
  }
  bar.append(node('strong','Private review'),status,retry,refresh)
  const leave = event => {
    if (!pending.size) return
    flush()
    event.preventDefault()
    event.returnValue = true
  }
  const hide = () => { if (document.hidden) flush() }
  document.addEventListener('visibilitychange',hide)
  window.addEventListener('pagehide',flush)
  window.addEventListener('beforeunload',leave)
  function dispose() {
    clearTimeout(timer)
    window.removeEventListener('beforeunload',leave)
    window.removeEventListener('pagehide',flush)
    document.removeEventListener('visibilitychange',hide)
  }
  function change(entry) {
    pending.delete(entry.id)
    pending.set(entry.id,entry)
    if (conflict) return
    status.textContent = 'Saving…'
    retry.hidden = true
    clearTimeout(timer)
    timer = setTimeout(flush,450)
  }
  async function send() {
    while (pending.size) {
      const entries = [...pending.values()]
      const body = JSON.stringify({version,entries,last:entries.at(-1).id})
      try {
        const response = await write(body)
        version = response.version
        for (const entry of entries) if (pending.get(entry.id) === entry) pending.delete(entry.id)
      } catch (error) {
        conflict = error.status === 409
        status.textContent = 'Unsaved. ' + error.message
        retry.hidden = conflict
        refresh.hidden = !conflict
        bar.classList.add('save-failed')
        return false
      }
    }
    status.textContent = 'Saved'
    bar.classList.remove('save-failed')
    return true
  }
  function flush() {
    clearTimeout(timer)
    if (conflict) return Promise.resolve(false)
    if (saving) return saving
    if (!pending.size) return Promise.resolve(true)
    retry.hidden = true
    status.textContent = 'Saving…'
    saving = send().finally(() => { saving = null })
    return saving
  }
  return {bar,change,flush,dispose,version:() => version,dirty:() => pending.size > 0}
}
