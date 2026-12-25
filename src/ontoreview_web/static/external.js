// Optional transfers live outside the immutable local assessment.
const names = {oops:'OOPS! pitfall scan', iri:'Ontology IRI', ols:'OLS repository', endpoints:'Endpoint access'}

export function externalChecks({node, button, paragraph, table, picker, api, path, guest}) {
  const panel = node('details', '', 'check-coverage external-checks')
  panel.dataset.featurehubPrivate = ''
  panel.append(node('summary', 'External checks'))
  if (guest) {
    panel.append(paragraph('Sign in to preview optional requests to OOPS!, OLS and addresses in your ontology. Your local report is ready to use.'))
    return panel
  }
  const main = node('div')
  const history = node('div')
  const status = paragraph('')
  status.role = 'status'
  const refresh = button('Refresh results', load)
  let loaded = false
  panel.append(paragraph('Your assessment stays local. Choose a check to see exactly what it shares. Each transfer needs your approval.'), main, status, history, refresh)
  panel.ontoggle = () => { if (panel.open && !loaded) load() }

  function post(action, body) {
    return api(path + '/' + action, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
  }

  async function load() {
    loaded = true
    refresh.disabled = true
    status.textContent = 'Loading available checks…'
    try {
      const {services, recent, limit} = await api(path)
      if (!panel.isConnected) return
      main.querySelectorAll('.review-field').forEach(field => field.disposePicker?.())
      main.replaceChildren(...services.map(serviceRow))
      status.textContent = 'Up to ' + limit + ' checks per account each day, resetting at midnight UTC. Failed attempts count.'
      history.replaceChildren()
      if (recent.length) {
        history.append(node('h3', 'Your recent checks'))
        for (const row of recent) {
          const outcome = row.outcome
          const item = node('details', '', 'external-result')
          const state = outcome?.state || 'running'
          const summary = node('summary', names[row.service])
          summary.append(node('span', {completed:'Completed',failed:'Failed',running:'Running'}[state], 'external-state ' + state))
          item.append(summary, paragraph(row.provider), paragraph(row.label), paragraph(row.scope),
            paragraph(new Date(row.consented_at).toLocaleString()))
          item.open = row === recent[0]
          if (outcome) {
            item.append(node('p', outcome.message))
            if (outcome.rows.length) item.append(table(['Finding', 'Details'], outcome.rows))
          } else item.append(paragraph('Refresh to check for a result.'))
          history.append(item)
        }
      }
    } catch (error) {
      status.textContent = error.message
      loaded = false
    } finally { refresh.disabled = false }
  }

  function serviceRow({service, targets, notes}) {
    const row = node('section', '', 'external-row')
    const title = node('h3', names[service])
    row.append(title)
    if (!targets.length) title.append(node('span','Skipped','external-state'))
    for (const note of notes) row.append(paragraph(note))
    if (!targets.length) return row
    let target = 0, pending = false
    const form = node('div', '', 'external-preview')
    const message = paragraph('')
    message.role = 'status'
    const preview = button('Preview transfer', async () => {
      if (pending) return
      preview.disabled = true
      const choice = {service, target}
      message.textContent = 'Preparing preview…'
      try {
        const data = await post('preview', choice)
        if (target !== choice.target) return
        preview.hidden = true
        message.textContent = ''
        const label = node('label')
        const consent = node('input')
        consent.type = 'checkbox'
        label.append(consent, node('span','I agree to send the data shown above to ' + data.provider + ' for this check.'))
        const send = button('Send and run check', async () => {
          if (!consent.checked || send.disabled) return
          form.replaceChildren()
          pending = true
          refresh.disabled = true
          message.textContent = 'Waiting for ' + data.provider + '…'
          try {
            await post('run', {...choice, ticket:data.ticket, consent:true})
            await load()
            history.querySelector('summary')?.focus()
          } catch (error) {
            message.textContent = error.message
          } finally {
            pending = false
            refresh.disabled = false
            preview.hidden = false
          }
        }, true)
        send.disabled = true
        consent.onchange = () => { send.disabled = !consent.checked }
        const cancel = button('Cancel', () => { reset(); preview.focus() })
        const content = node('pre', data.content)
        content.tabIndex = 0
        form.replaceChildren(node('strong', data.provider), paragraph(data.scope), content, label, send, cancel)
        content.focus({preventScroll:true})
      } catch (error) {
        message.textContent = error.message
      } finally { preview.disabled = false }
    })
    function reset() {
      if (pending) return
      form.replaceChildren()
      message.textContent = ''
      preview.hidden = false
    }
    if (targets.length > 1) {
      const options = targets.map((name, i) => ({id:String(i), name}))
      row.append(picker(service === 'ols' ? 'External term' : 'Address', options, '0', id => {
        target = Number(id)
        reset()
      }))
    } else row.append(paragraph(targets[0]))
    row.append(preview, message, form)
    return row
  }
  return panel
}
