import {draftControl} from './drafts.js'
import {choice,fold,node} from './build.js'

function inputFor(field) {
  let input
  if (field.choices.length && ['license','choice'].includes(field.kind)) {
    input = choice(field.choices,field.value || field.choices[0][0])
  } else {
    input = node(['textarea','creators'].includes(field.kind) ? 'textarea' : 'input')
    input.value = field.value || ''
    input.maxLength = 4000
  }
  input.required = true
  const label = node('label',field.label,'review-field')
  label.append(input)
  if (field.hint) label.append(node('span',field.hint,'or-hint'))
  return {input,label}
}

function editor(item, selected, sync, drafts) {
  const box = node('div','','fix-editor')
  if (item.explanation) box.append(node('p',item.explanation,'or-hint'))
  if (!item.yaml) box.append(node('p','This change requires a Turtle copy of the LinkML schema.','tool-note'))
  const fields = {}
  for (const field of item.fields) {
    const {input,label} = inputFor(field)
    fields[field.name] = input
    box.append(label)
    const control = draftControl(item,field,input,drafts?.request)
    if (control) box.append(control)
  }
  let index = 0
  if (item.options.length) {
    const diff = node('div')
    const preview = () => {
      const option = item.options[index]
      diff.replaceChildren(node('p',option.reason || option.label,'or-hint'))
      for (const [type,prefix] of [['remove','− '],['add','+ ']]) {
        for (const triple of option[type]) diff.append(node('code',prefix + triple.join(' '),'diff-' + type))
      }
    }
    if (item.options.length > 1) {
      const select = choice(item.options.map((o,i) => [i,o.label]),0)
      select.setAttribute('aria-label','Proposed change')
      select.onchange = () => { index = select.selectedIndex; preview() }
      box.append(select)
    }
    preview()
    box.append(diff)
  }
  const decision = () => {
    const values = {}
    for (const [key,input] of Object.entries(fields)) {
      if (!input.value.trim() || !input.checkValidity()) {
        input.focus()
        input.reportValidity()
        return null
      }
      values[key] = input.value
    }
    return {id:item.id,fingerprint:item.fingerprint,option:index,values}
  }
  box.addEventListener('input', () => { selected.checked = true; sync() })
  return {box,decision}
}

export function fixReview(web, submit, feedback, drafts) {
  const panel = fold('Review fixes (' + web.suggestion_count + ')',Boolean(web.missing?.length))
  panel.classList.add('fix-review')
  panel.append(node('p','Select changes to save in a new copy. Your original file and report stay intact.','or-hint'))
  if (web.suggestion_count > web.suggestions.length) panel.append(node('p','Showing the first ' + web.suggestions.length + ' suggestions within the report size limit.','tool-note'))
  if (drafts && web.suggestions.some(item => item.kind === 'U' && ['OR002','OR011','OR012','OR013'].includes(item.rule))) {
    const hint = node('p','','or-hint')
    if (drafts.request) {
      hint.textContent = 'Open a missing description, definition, domain or range to preview an optional AI draft. Review each suggestion before using it.'
    } else {
      const signIn = node('a','Sign in')
      signIn.href = '/auth'
      hint.append(signIn,' for optional AI drafts. You can enter your own changes here as a guest.')
    }
    panel.append(hint)
  }
  const toolbar = node('div','','tool-actions')
  const safe = node('button','Select safe fixes','or-button')
  const clear = node('button','Clear selection','or-button')
  const filter = choice([['all','All suggestions'],['required','Required for docs'],['safe','Safe fixes'],['fields','Needs your input'],['manual','Manual review'],['selected','Selected']], 'all')
  filter.setAttribute('aria-label','Filter suggestions')
  toolbar.append(filter,safe,clear)
  const list = node('div','','fix-list')
  const more = node('button','Show more suggestions','or-button')
  const go = node('button','','or-button primary')
  const actions = node('div','','tool-actions')
  const status = node('span','','or-hint')
  status.setAttribute('aria-live','polite')
  actions.append(go,status)
  panel.append(toolbar,list,more,actions)
  const rows = web.suggestions.map(item => {
    const row = node('div','','fix-row')
    const tick = node('input')
    tick.type = 'checkbox'
    tick.setAttribute('aria-label','Select ' + item.title + ' ' + (item.subject || ''))
    tick.disabled = item.kind === 'M' || (!item.fields.length && !item.options.length)
    const details = node('details')
    const summary = node('summary')
    const label = node('span',item.title)
    const flags = item.required ? 'Required for docs' : item.safe ? 'Safe' : item.flags.includes('breaking') ? 'Breaking change' : item.source
    label.append(node('span',flags,item.safe ? 'fix-badge safe' : 'fix-badge'))
    summary.append(label,node('small',[item.rule,item.subject].filter(Boolean).join('  ')))
    details.append(summary)
    row.append(tick,details)
    let edit
    function open() {
      if (!edit) {
        edit = editor(item,tick,sync,drafts)
        details.append(edit.box)
      }
      return edit
    }
    details.ontoggle = () => { if (details.open) open() }
    tick.onchange = () => {
      if (tick.checked && !item.safe) details.open = true
      sync()
    }
    return {row,tick,details,item,open}
  })
  let limit = 20
  function redraw() {
    const subset = rows.filter(({item,tick}) => ({
      all:true,required:item.required,safe:item.safe,fields:item.fields.length,
      manual:tick.disabled,selected:tick.checked,
    })[filter.value])
    list.replaceChildren(...subset.slice(0,limit).map(r => r.row))
    if (!subset.length) list.append(node('p','No suggestions match this filter.','or-hint'))
    more.hidden = limit >= subset.length
  }
  function sync() {
    const count = rows.filter(r => r.tick.checked).length
    status.textContent = count + ' selected'
    go.textContent = web.options?.output !== 'check' ? 'Save revised copy and build docs' : 'Save revised copy'
    go.disabled = !count
    clear.disabled = !count
    safe.disabled = !rows.some(r => r.item.safe && !r.tick.checked && !r.tick.disabled)
  }
  filter.onchange = () => { limit = 20; redraw() }
  more.onclick = () => { limit += 20; redraw() }
  safe.onclick = () => {
    for (const r of rows) if (r.item.safe && !r.tick.disabled) r.tick.checked = true
    redraw()
    sync()
  }
  clear.onclick = () => {
    for (const r of rows) r.tick.checked = false
    redraw()
    sync()
  }
  go.onclick = async () => {
    const fixes = []
    for (const [index,r] of rows.entries()) {
      if (!r.tick.checked) continue
      const edit = r.open()
      const decision = edit.decision()
      if (!decision) {
        filter.value = 'all'
        limit = Math.max(limit,index + 1)
        redraw()
        r.details.open = true
        edit.decision()
        status.textContent = 'Complete the selected fields first.'
        return
      }
      fixes.push(decision)
    }
    if (fixes.length > 250 || new TextEncoder().encode(JSON.stringify(fixes)).length > 62000) {
      status.textContent = 'Select fewer changes for this copy.'
      return
    }
    go.disabled = true
    try { await submit({fixes}) }
    catch (error) { feedback(error.message); sync() }
  }
  redraw()
  sync()
  return panel
}
