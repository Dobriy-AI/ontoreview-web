import {draftBatch} from './batch.js'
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

const missingImpact = {
  timeout:'Checking this suggestion took too long.',
  budget:'This assessment reached its preview time limit.',
  error:'OntoReview could not check this suggestion on a copy.',
  size:'The preview exceeded the report size limit.',
}

function impactPanel(item,index) {
  const panel = node('div','','fix-impact')
  const result = item.checked?.options?.[index]
  if (!Array.isArray(result?.fixed) || !Array.isArray(result?.new_findings)) {
    const reason = missingImpact[item.checked?.unavailable] ||
      'This report has no preview for this option. Use Run current checks to create a fresh assessment.'
    panel.classList.add('impact-unavailable')
    panel.append(node('strong','Preview unavailable'),node('span',reason))
    return panel
  }
  for (const [title,findings,style] of [
    ['Would resolve',result.fixed,'resolved'],
    ['Would introduce',result.new_findings,'introduced'],
  ]) {
    const group = node('div','','impact-group ' + (findings.length ? style : 'unchanged'))
    const heading = node('strong',title)
    heading.append(node('span',String(findings.length),'impact-count'))
    group.append(heading)
    if (findings.length) {
      const list = node('ul')
      for (const message of findings) {
        const row = node('li')
        const rule = message.match(/^[A-Z]+[0-9]+ /)?.[0]
        if (rule) row.append(node('b',rule.trim(),'impact-rule'))
        row.append(message.slice(rule?.length || 0))
        list.append(row)
      }
      group.append(list)
    } else {
      group.append(node('span',style === 'resolved' ? 'No findings resolved.' : 'No new findings.'))
    }
    panel.append(group)
  }
  return panel
}

function editor(item, entry, changed, drafts) {
  const box = node('div','','fix-editor')
  if (item.explanation) box.append(node('p',item.explanation,'or-hint'))
  if (!item.yaml) box.append(node('p','This change requires a Turtle copy of the LinkML schema.','tool-note'))
  const fields = {}
  for (const field of item.fields) {
    const {input,label} = inputFor(field)
    if (Object.hasOwn(entry.values,field.name)) input.value = entry.values[field.name]
    fields[field.name] = input
    box.append(label)
    const origin = node('div','','kept-draft')
    function showDraft() {
      const draft = entry.draft
      if (draft?.field !== field.name) return
      const edited = input.value !== draft.value
      origin.replaceChildren(node('strong','OpenAI / ' + draft.model + (edited ? ' (edited)' : '')))
      if (edited) origin.append(node('p','Original suggestion: ' + draft.value))
    }
    input.addEventListener('input',showDraft)
    showDraft()
    box.append(origin)
    const control = draftControl(item,field,input,drafts?.request,({model,field,value,receipt}) => {
      entry.draft = {model,field,value,receipt}
    })
    if (control) box.append(control)
  }
  let index = entry.option
  if (item.options.length) {
    const diff = node('div','','option-preview')
    const impact = node('div')
    impact.setAttribute('aria-live','polite')
    impact.setAttribute('aria-atomic','true')
    const preview = () => {
      const option = item.options[index]
      impact.replaceChildren(impactPanel(item,index))
      const reason = option.reason?.replace(/; ([a-z])/g,(_,letter) => '. ' + letter.toUpperCase())
      diff.replaceChildren(node('p',reason || option.label,'or-hint'))
      for (const [type,prefix] of [['remove','− '],['add','+ ']]) {
        for (const triple of option[type]) {
          const line = node('code','','diff-' + type)
          line.append(node('span',prefix),node('span',triple.join(' ')))
          diff.append(line)
        }
      }
    }
    if (item.options.length > 1) {
      const select = choice(item.options.map((o,i) => [i,o.label]),index)
      select.setAttribute('aria-label','Proposed change')
      select.onchange = () => {
        index = select.selectedIndex
        entry.option = index
        preview()
        // Browsing another option never approves it, even after accepting the previous one.
        changed('editing')
      }
      const label = node('label','Proposed change','review-field')
      label.append(select)
      box.append(label)
    }
    preview()
    const scope = node('p','Built-in checks cover this option alone. Saving a revised copy rechecks all accepted changes together.','or-hint impact-scope')
    box.append(diff,impact,scope)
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
  const capture = () => {
    entry.values = Object.fromEntries(Object.entries(fields).map(([name,input]) => [name,input.value]))
    entry.option = index
  }
  if (item.fields.length) box.addEventListener('input', () => changed(entry.draft ? 'editing' : 'accepted'))
  function useDraft(draft) {
    const {model,field,value,receipt} = draft
    entry.draft = {model,field,value,receipt}
    fields[field].value = value
    fields[field].dispatchEvent(new Event('input',{bubbles:true}))
  }
  return {box,decision,capture,useDraft}
}

export function fixReview(web, submit, feedback, drafts, saved, progress) {
  const panel = fold('Review fixes (' + web.suggestion_count + ')',Boolean(web.missing?.length))
  panel.classList.add('fix-review')
  panel.dataset.featurehubPrivate = ''
  if (saved.last || Object.keys(saved.pending || {}).length) panel.open = true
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
  if (drafts?.batch) {
    const batch = draftBatch(web,saved.pending || {},drafts.batch,useDraft)
    if (batch) panel.append(batch)
  }
  const toolbar = node('div','','tool-actions')
  const safe = node('button','Select safe fixes','or-button')
  const clear = node('button','Clear selection','or-button')
  const filter = choice([['all','All suggestions'],...(drafts?.batch ? [['drafts','AI drafts']] : []),['required','Required for docs'],['safe','Safe fixes'],['fields','Needs your input'],['manual','Manual review'],['selected','Selected']], 'all')
  filter.setAttribute('aria-label','Filter suggestions')
  const ignored = node('button','','or-button')
  toolbar.append(filter,safe,clear,ignored)
  const list = node('div','','fix-list')
  const more = node('button','Show more suggestions','or-button')
  const go = node('button','','or-button primary')
  const actions = node('div','','tool-actions')
  const status = node('span','','or-hint')
  status.setAttribute('aria-live','polite')
  actions.append(go,status)
  panel.append(progress.bar,toolbar,list,more,actions)
  const future = new Set(saved.future)
  const rows = [...(web.refinements || []).filter(item => saved.entries[item.id]),...web.suggestions].map(makeRow)
  function makeRow(item) {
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
    const entry = saved.entries[item.id] || {
      id:item.id,fingerprint:item.fingerprint,values:{},option:0,status:'editing'
    }
    if (!saved.entries[item.id] || entry.status === 'future') {
      entry.status = future.has(item.id) ? 'future' : 'editing'
    }
    const hidden = () => ['future','ignored'].includes(entry.status)
    const manual = tick.disabled
    const buttons = node('div','','tool-actions decision-actions')
    const accept = node('button','','or-button')
    const once = node('button','Ignore','or-button')
    const always = node('button','Ignore in future builds','or-button')
    const restore = node('button','Restore','or-button')
    const badge = node('span','','fix-badge decision-badge')
    const warning = node('span','','fix-badge impact-warning')
    label.append(badge,warning)
    buttons.append(accept,once,always,restore)
    details.append(buttons)
    let edit
    function open() {
      if (!edit) {
        edit = editor(item,entry,set,drafts)
        details.insertBefore(edit.box,buttons)
      }
      edit.box.hidden = hidden()
      return edit
    }
    function display() {
      tick.checked = entry.status === 'accepted'
      tick.disabled = manual || hidden()
      accept.textContent = tick.checked ? 'Undo' : 'Accept'
      accept.classList.toggle('primary',!tick.checked && item.options.length > 0)
      accept.hidden = tick.disabled
      once.hidden = always.hidden = hidden()
      restore.hidden = !hidden()
      badge.textContent = {accepted:'Accepted',ignored:'Ignored once',future:'Ignored in future builds',editing:entry.draft ? 'AI draft for review' : ''}[entry.status] || ''
      badge.hidden = !badge.textContent
      const count = item.checked?.options?.[entry.option]?.new_findings?.length
      warning.hidden = !count || hidden()
      warning.textContent = count ? 'Would add ' + count + (count === 1 ? ' finding' : ' findings') : ''
      if (edit) edit.box.hidden = hidden()
    }
    function set(value,bulk=false) {
      if (value === 'accepted' && manual) return
      entry.status = value
      display()
      if (edit || (tick.checked && item.fields.length)) open().capture()
      progress.change(structuredClone(entry))
      if (!bulk) sync()
    }
    details.ontoggle = () => { if (details.open && !hidden()) open() }
    tick.onchange = () => {
      if (tick.checked && !item.safe) details.open = true
      set(tick.checked ? 'accepted' : 'editing')
    }
    accept.onclick = () => set(tick.checked ? 'editing' : 'accepted')
    once.onclick = () => { set('ignored'); redraw() }
    always.onclick = () => { set('future'); redraw() }
    restore.onclick = () => { set('editing'); reveal(item.id) }
    display()
    return {row,tick,details,item,open,hidden,set,entry}
  }
  async function useDraft(item,draft) {
    let target = rows.find(row => row.item.id === item.id)
    if (!target) {
      target = makeRow(item)
      rows.unshift(target)
    }
    const {entry} = target
    if ((entry.status !== 'editing' || entry.values[draft.field]) &&
        !confirm('Replace the current decision and text with this draft for review?')) return false
    entry.status = 'editing'
    reveal(item.id)
    target.open().useDraft(draft)
    return progress.flush()
  }
  let limit = 20
  let showIgnored = false
  function redraw() {
    const count = rows.filter(r => r.hidden()).length
    if (!count) showIgnored = false
    ignored.textContent = showIgnored ? 'Back to suggestions' : 'Show ignored (' + count + ')'
    ignored.disabled = !count
    ignored.setAttribute('aria-pressed',String(showIgnored))
    filter.disabled = showIgnored
    const subset = rows.filter(({item,tick,hidden,entry}) => showIgnored ? hidden() : !hidden() && ({
      all:true,drafts:Boolean(entry.draft),required:item.required,safe:item.safe,fields:item.fields.length,
      manual:tick.disabled,selected:tick.checked,
    })[filter.value])
    list.replaceChildren(...subset.slice(0,limit).map(r => r.row))
    if (!subset.length) list.append(node('p',count ? 'No matching suggestions. Use Show ignored to restore a finding.' : 'No suggestions match this filter.','or-hint'))
    more.hidden = limit >= subset.length
  }
  function reveal(id) {
    const index = rows.findIndex(r => r.item.id === id)
    if (index < 0) return
    const row = rows[index]
    showIgnored = row.hidden()
    filter.value = 'all'
    limit = Math.max(20,index + 1)
    redraw()
    row.details.open = true
    if (!showIgnored) row.open()
    requestAnimationFrame(() => row.row.scrollIntoView({block:'center'}))
  }
  ignored.onclick = () => { showIgnored = !showIgnored; limit = 20; redraw() }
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
    for (const r of rows) if (r.item.safe && !r.tick.disabled && !r.tick.checked) r.set('accepted',true)
    redraw()
    sync()
  }
  clear.onclick = () => {
    for (const r of rows) if (r.tick.checked) r.set('editing',true)
    redraw()
    sync()
  }
  go.onclick = async () => {
    const fixes = []
    for (const r of rows) {
      if (!r.tick.checked) continue
      const edit = r.open()
      const decision = edit.decision()
      if (!decision) {
        reveal(r.item.id)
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
    try {
      if (!await progress.flush()) {
        progress.bar.scrollIntoView({block:'center'})
        sync()
        return
      }
      await submit(progress.version())
    } catch (error) { feedback(error.message); sync(); status.textContent = error.message }
  }
  redraw()
  sync()
  if (saved.last) reveal(saved.last)
  return panel
}
