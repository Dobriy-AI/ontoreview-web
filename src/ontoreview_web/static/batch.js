import {fold,node} from './build.js'

const labels = {
  OR002:'Draft description',OR011:'Draft definition',OR012:'Suggest domain',
  OR013:'Suggest range',FX010:'Refine definition',
}

export function draftBatch(web, pending, request, use) {
  const items = [...web.suggestions.filter(item => item.kind === 'U' && labels[item.rule]),
    ...(web.refinements || [])]
  if (!items.length) return null
  const byId = new Map(items.map(item => [item.id,item]))
  const chosen = new Set()
  const panel = fold('AI drafts and definition refinement',Boolean(Object.keys(pending).length))
  panel.classList.add('draft-batch')
  const intro = node('p','Choose up to five fields. Preview the text before sending it to OpenAI. Each attempt uses one request, including unsuccessful attempts.','or-hint')
  const search = node('input')
  search.type = 'search'
  search.placeholder = 'Filter by term, IRI or field'
  search.setAttribute('aria-label',search.placeholder)
  const list = node('div','','batch-list')
  const actions = node('div','','tool-actions')
  const preview = node('button','Preview requests','or-button')
  const count = node('span','','or-hint')
  const status = node('p','','batch-status')
  status.setAttribute('role','status')
  const review = node('div','','draft-body')
  review.hidden = true
  const results = node('div','','batch-results')
  const failures = node('div','','batch-failures')
  actions.append(preview,count)
  panel.append(intro,review,status,failures,results,search,list,actions)

  const names = new Map((web.terms || []).map(term => [term.iri,term.label]))
  const title = item => {
    const name = item.label || names.get(item.subject)
    return labels[item.rule] + (name ? ' for ' + name : '')
  }
  function header(item) {
    const text = node('span')
    text.append(node('strong',title(item)),node('small',item.subject || 'Ontology'))
    return text
  }
  function update() {
    count.textContent = chosen.size + ' of 5 selected'
    preview.disabled = !chosen.size
    for (const box of list.querySelectorAll('input')) box.disabled = chosen.size === 5 && !box.checked
  }
  function choices() {
    const query = search.value.toLowerCase().trim()
    list.replaceChildren()
    for (const item of items) {
      if (pending[item.id] || ![title(item),item.subject].join(' ').toLowerCase().includes(query)) continue
      const label = node('label')
      const box = node('input')
      box.type = 'checkbox'
      box.checked = chosen.has(item.id)
      box.onchange = () => {
        if (box.checked) chosen.add(item.id)
        else chosen.delete(item.id)
        status.textContent = ''
        update()
      }
      label.append(box,header(item))
      list.append(label)
    }
    if (!list.childElementCount) list.append(node('p','No matching fields available.','or-hint'))
    update()
  }
  search.oninput = choices
  function ready() {
    results.replaceChildren()
    if (Object.keys(pending).length) results.append(node('strong','Ready for review'))
    for (const [id,draft] of Object.entries(pending)) {
      const item = byId.get(id)
      if (!item) continue
      const row = node('div','','batch-result')
      const controls = node('div','','tool-actions')
      const edit = node('button','Review draft','or-button primary')
      const discard = node('button','Discard draft','or-button')
      row.append(header(item))
      if (item.current) row.append(node('p','Current definition: ' + item.current,'or-hint'))
      row.append(node('p',draft.label,'draft-value'),node('p',draft.reason),
        node('small','OpenAI / ' + draft.model),controls)
      controls.append(edit,discard)
      results.append(row)
      async function resolve(keep) {
        edit.disabled = discard.disabled = true
        try {
          if (keep) {
            if (!await use(item,draft)) return
          } else {
            await request('discard',{id,receipt:draft.receipt})
          }
          delete pending[id]
          row.remove()
          if (!Object.keys(pending).length) results.replaceChildren()
          choices()
        } catch (error) {
          status.textContent = error.message
        } finally { edit.disabled = discard.disabled = false }
      }
      edit.onclick = () => resolve(true)
      discard.onclick = () => resolve(false)
    }
  }
  function reset() {
    search.hidden = list.hidden = actions.hidden = false
    review.replaceChildren()
    review.hidden = true
    choices()
  }
  preview.onclick = async () => {
    search.hidden = list.hidden = actions.hidden = true
    status.textContent = 'Preparing the preview…'
    failures.replaceChildren()
    try {
      const plan = await request('preview',{ids:[...chosen]})
      const total = plan.items.length
      const number = total + (total === 1 ? ' request' : ' requests')
      status.textContent = ''
      const back = node('button','Change selection','or-button')
      const send = node('button','Send ' + number + ' to OpenAI','or-button primary')
      const controls = node('div','','tool-actions')
      controls.append(send,back)
      back.onclick = () => { reset(); preview.focus() }
      review.hidden = false
      review.append(node('strong',number + ' / ' + plan.remaining + ' left today'),
        node('p','OpenAI / ' + plan.model + '. Only send content you have permission to share. Your allowance resets at midnight UTC.'))
      if (plan.shortfall) {
        send.disabled = true
        review.append(node('strong','Remove ' + plan.shortfall + (plan.shortfall === 1 ? ' field' : ' fields') + ' to fit today’s allowance.','batch-shortfall'))
      }
      for (const item of plan.items) {
        review.append(header(byId.get(item.id)),node('pre',item.context))
      }
      review.append(controls)
      back.focus({preventScroll:true})
      review.scrollIntoView({block:'nearest'})
      send.onclick = async () => {
        results.hidden = true
        let cancelled = false
        let ticket = plan.ticket
        let attempted = 0, completed = 0, remaining = plan.remaining
        const stop = node('button','Cancel remaining requests','or-button')
        stop.onclick = () => {
          cancelled = true
          stop.disabled = true
          status.textContent = 'Stopping after the current request…'
        }
        review.replaceChildren(stop)
        try {
          while (ticket && !cancelled && panel.isConnected) {
            stop.hidden = attempted === total - 1
            status.textContent = 'Drafting ' + (attempted + 1) + ' of ' + total + '…'
            const result = await request('next',{ticket,consent:true})
            attempted++
            chosen.delete(result.id)
            remaining = result.remaining
            ticket = result.ticket
            if (result.draft) {
              pending[result.id] = result.draft
              completed++
            } else {
              failures.append(header(byId.get(result.id)),node('p',result.error))
            }
          }
          status.textContent = (cancelled ? 'Cancelled. ' : '') + completed + ' of ' + total +
            (total === 1 ? ' draft ready. ' : ' drafts ready. ') + remaining +
            (remaining === 1 ? ' request left today.' : ' requests left today.') +
            (completed ? ' Review and accept each change separately.' : '')
        } catch (error) {
          status.textContent = error.message + ' Reopen this review to check for saved drafts.'
        } finally {
          results.hidden = false
          reset()
          ready()
        }
      }
    } catch (error) { reset(); status.textContent = error.message }
  }
  choices()
  ready()
  return panel
}
