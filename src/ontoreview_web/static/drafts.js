import {node} from './build.js'

const fields = new Set(['description','definition','domain','range'])

export function draftControl(item, field, input, request, keep) {
  if (!request || item.kind !== 'U' || !fields.has(field.name) ||
      !['OR002','OR011','OR012','OR013'].includes(item.rule)) return null

  const panel = node('div','','draft-control')
  panel.dataset.featurehubPrivate = ''
  const open = node('button',field.kind === 'choice' ? 'Suggest with AI' : 'Draft with AI','or-button draft-open')
  open.type = 'button'
  open.setAttribute('aria-expanded','false')
  const body = node('div','','draft-body')
  body.hidden = true
  const status = node('p','','or-hint')
  status.setAttribute('role','status')
  const cancel = node('button','Close','or-button')
  cancel.type = 'button'
  const action = node('button','','or-button primary')
  action.type = 'button'
  const controls = node('div','','tool-actions')
  controls.append(action,cancel)
  panel.append(open,body)
  function close() {
    body.hidden = true
    body.replaceChildren()
    open.hidden = false
    open.setAttribute('aria-expanded','false')
    open.focus()
  }
  cancel.onclick = close
  function fail(error) {
    status.textContent = error.message
    action.hidden = true
    cancel.disabled = false
    cancel.focus()
  }
  function remaining(count) {
    return count + ' AI request' + (count === 1 ? '' : 's') + ' left today. Resets at midnight UTC.'
  }
  open.onclick = async () => {
    action.onclick = null
    open.hidden = true
    open.setAttribute('aria-expanded','true')
    body.hidden = false
    body.replaceChildren(status,controls)
    status.textContent = 'Preparing a preview…'
    action.hidden = true
    cancel.disabled = true
    try {
      const preview = await request(item.id,false)
      if (!panel.isConnected) return close()
      const disclosure = node('p','Only send content you have permission to share. OpenAI will receive the text below to draft this field.')
      body.replaceChildren(node('strong','Review what you’ll send'),disclosure,node('pre',preview.context),status,controls)
      status.textContent = remaining(preview.remaining)
      action.textContent = 'Send to OpenAI'
      action.hidden = !preview.remaining
      action.disabled = false
      cancel.disabled = false
      cancel.focus()
      action.onclick = async () => {
        action.disabled = cancel.disabled = true
        status.textContent = 'Drafting with OpenAI…'
        try {
          const draft = await request(item.id,true)
          if (draft.field !== field.name) throw new Error('This draft does not match the field.')
          const title = node('strong','Review the AI suggestion')
          const model = node('small','OpenAI / ' + draft.model)
          body.replaceChildren(title,node('p',draft.label,'draft-value'),node('p',draft.reason),model,status,controls)
          status.textContent = remaining(draft.remaining)
          action.disabled = cancel.disabled = false
          action.textContent = 'Use suggestion'
          action.onclick = () => {
            keep(draft)
            input.value = draft.value
            input.dispatchEvent(new Event('input',{bubbles:true}))
            input.dispatchEvent(new Event('change',{bubbles:true}))
            close()
            input.focus()
          }
          if (panel.isConnected) action.focus()
        } catch (error) { fail(error) }
      }
    } catch (error) { fail(error) }
  }
  return panel
}
