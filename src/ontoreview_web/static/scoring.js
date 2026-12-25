// Keep the fast alignment workflow available alongside the two model-backed profiles.
import {fold, node} from './build.js'

const modes = [
  ['alignment','Reference alignment','Find matching entities and compare their strength.','Assess alignment'],
  ['cdi','Cross-domain (CDI)','Add definition generality to the alignment score.','Calculate CDI'],
  ['si','Scientific (SI)','Calculate CDI and measure coverage across scientific fields.','Calculate CDI and SI'],
]

export function scoringForm(panel, candidates, saved, ui) {
  const {config, picker, button, paragraph, runOptions, submit, remember, feedback} = ui
  const jobs = runOptions(candidates)
  const domains = [{id:'auto',name:'Automatic from title and description'},
    ...Object.entries(config.scientific_fields).map(([id,name]) => ({id, name:id + ' ' + name}))]
  const slots = saved?.slots?.filter(slot => jobs.some(j => j.id === slot.id)).map(slot => ({...slot})) || []
  if (slots.length < 2) slots.splice(0, slots.length, ...jobs.slice(0,2).map(job => ({id:job.id,field:'auto'})))
  let mode = saved?.mode || 'alignment'
  const controls = node('fieldset','','score-modes')
  controls.append(node('legend','What would you like to measure?'))
  const sources = node('div','','score-sources')
  const add = button('Add reference', () => {
    const next = jobs.find(job => !slots.some(slot => slot.id === job.id))
    if (next) {
      slots.push({id:next.id, field:'auto'})
      draw()
      sources.lastChild.querySelector('button').focus()
    }
  })
  const note = paragraph('')
  note.role = 'status'
  const more = fold('Alignment settings')
  const form = node('form','','tool-grid')
  const only = node('label','','tool-tick')
  const classes = node('input')
  classes.type = 'checkbox'
  classes.checked = saved?.settings?.classes_only || false
  only.append(classes, 'Classes only')
  for (const [key,label,value,when] of [
    ['tau','Minimum match strength',0.5],['c_lex','Lexical confidence',0.9],
    ['rho_sub','Subsumption weight',0.8],['gamma','Discount per hierarchy step',0.8],
    ['k_max','Maximum hierarchy steps',3],['beta','CDI weight (β)',1,'cdi'],
    ['theta','CDI threshold',0.5,'cdi'],['theta_s','Field coverage threshold',0.3,'si'],
    ['p_min','Minimum field probability',0.15,'si'],
  ]) {
    const row = node('label',label,'review-field')
    const input = node('input')
    input.type = 'number'
    input.name = key
    input.required = true
    input.min = ['rho_sub','gamma','beta','theta_s'].includes(key) ? 0.01 : 0
    input.max = key === 'k_max' ? 6 : key === 'beta' ? 10 : 1
    input.step = key === 'k_max' ? 1 : 0.01
    input.value = saved?.settings?.[key] ?? value
    row.dataset.when = when || ''
    row.append(input)
    form.append(row)
  }
  const weightHint = paragraph('A CDI weight above 1 favours alignment. A weight below 1 favours generality.')
  more.append(only,form,weightHint)
  const run = button('', async () => {
    if (!form.checkValidity()) { more.open = true; form.reportValidity(); return }
    const settings = {scoring:mode,classes_only:classes.checked}
    for (const field of form.elements) if (!field.disabled) settings[field.name] = field.valueAsNumber
    if (mode === 'si') {
      settings.home_domain = slots[0].field === 'auto' ? '' : slots[0].field
      settings.reference_domains = slots.slice(1).map(slot => slot.field === 'auto' ? [] : [slot.field])
    }
    remember({mode,settings,slots:slots.map(slot => ({...slot}))})
    run.disabled = true
    try {
      await submit({profile:'interoperability',source_job_id:slots[0].id,reference_job_id:slots[1].id,
        additional_reference_job_ids:slots.slice(2).map(slot => slot.id), alignment:settings})
    } catch (error) { feedback(error.message); check() }
  },true)
  function check() {
    const ids = new Set(slots.map(slot => slot.id))
    const bytes = slots.reduce((n,slot) => n + (candidates.find(job => job.id === slot.id)?.source_bytes || 0),0)
    const issue = ids.size !== slots.length ? 'Choose a different run for each ontology.' :
      bytes > 20*1024*1024 ? 'Choose files totalling at most 20 MiB.' : ''
    run.disabled = !!issue
    add.disabled = slots.length >= config.max_references + 1 || ids.size === jobs.length
    note.textContent = issue || 'Use up to five references and 20 MiB in total. These checks run offline.'
  }
  function draw() {
    sources.querySelectorAll('.review-field').forEach(field => field.disposePicker())
    sources.replaceChildren()
    sources.classList.toggle('has-extra',slots.length > 2)
    const fieldMode = mode === 'si'
    for (const [index,slot] of slots.entries()) {
      const row = node('div','','score-source')
      const label = index ? 'Reference ' + index : 'Source ontology'
      row.append(picker(label, jobs, slot.id, id => {
        slot.id = id
        if (slot.field !== 'auto') { slot.field = 'auto'; draw() }
        check()
      }))
      if (fieldMode) row.append(picker(index ? label + ' field' : 'Source field', domains, slot.field, value => { slot.field = value }))
      if (index > 1) {
        const remove = button('Remove', () => { slots.splice(index,1); draw(); add.focus() })
        remove.setAttribute('aria-label','Remove reference ' + index)
        row.append(remove)
      }
      sources.append(row)
    }
    for (const row of form.children) {
      const level = row.dataset.when
      const hidden = level === 'si' ? !fieldMode : level === 'cdi' && mode === 'alignment'
      row.hidden = hidden
      row.querySelector('input').disabled = hidden
    }
    weightHint.hidden = mode === 'alignment'
    run.textContent = modes.find(item => item[0] === mode)[3]
    check()
  }
  for (const [key,name,hint] of modes) {
    const option = node('label')
    const radio = node('input')
    radio.type = 'radio'
    radio.name = 'score-mode'
    radio.value = key
    radio.checked = key === mode
    radio.onchange = () => { mode = key; draw() }
    const description = node('span')
    description.append(node('strong',name),node('span',hint))
    option.append(radio,description)
    controls.append(option)
  }
  panel.append(controls,sources,add,note,more,run)
  draw()
}

const score = value => value == null ? 'Unavailable' : value.toFixed(3)
export function scoreSummary(panel, report, {stats, paragraph, table}) {
  const {summary,alignment,scientific,provenance} = report
  const fields = scientific?.summary
  const numbers = [['Reference alignment',score(summary.align)],['Aligned entities',summary.n_aligned_entities + ' / ' + summary.n_entities],
    ['Definition coverage',Math.round(summary.definition_coverage * 100) + '%']]
  if (provenance?.model) {
    numbers.push(['Generality',score(summary.gen)],['CDI',score(summary.cdi)])
    if (alignment.scoring === 'si') numbers.push(['SI, fields covered',fields?.si ?? 'Unavailable'])
  }
  const metrics = stats(numbers)
  if (provenance?.model) {
    metrics.children[4].classList.add('score-highlight')
    if (alignment.scoring === 'si') metrics.lastChild.classList.add('score-highlight')
  }
  panel.append(metrics)
  for (const note of report.notes || []) panel.append(node('p',note,'score-note'))
  panel.append(paragraph('Reference alignment averages match strength from 0 to 1. Review the evidence for each match.'))
  if (summary.cdi != null) {
    panel.append(paragraph('CDI combines alignment and definition generality. This result ' +
      (summary.interoperable ? 'meets' : 'falls below') + ' the threshold of ' + alignment.theta + '.'))
  }
  if (fields) {
    const section = node('section','','score-coverage')
    section.append(node('h3','Scientific field coverage'))
    const origin = fields.home_domain_source === 'user' ? 'selected manually' : fields.home_domain_source.replace('classifier (p = ', 'inferred with probability ').replace(')', '')
    section.append(paragraph('The source field is ' + fields.home_domain + ', ' + origin + '. SI counts other fields with CDI of at least ' + fields.theta_s + '.'))
    if (fields.si != null) section.append(paragraph('Normalised SI is ' + score(fields.si_normalised) + ' across ' + (fields.taxonomy_size - 1) + ' other fields.'))
    section.append(paragraph(scientific.unrepresented + ' other fields have no reference in this run.'))
    if (fields.n_correspondences_removed_upper) section.append(paragraph(fields.n_correspondences_removed_upper + ' upper-level matches were excluded.'))
    if (scientific.domains.length) section.append(table(['Scientific field','References','Alignment','CDI','Coverage'],scientific.domains.map(row => [
      row.domain + ' ' + row.name, row.reference_ontologies.map(id => report.references.find(r => r.id === id)?.name).join(', '),
      score(row.align_delta),score(row.cdi_delta),row.covered ? 'Covered' : 'Below threshold',
    ])))
    panel.append(section)
  }
  if (!provenance) return
  const versions = fold('Model and reference versions')
  versions.append(paragraph('OntoReview ' + provenance.engine_version + ', revision ' + provenance.engine_revision))
  if (provenance.model) {
    const m = provenance.model
    versions.append(paragraph((m.used ? 'Model used' : 'Model requested') + ' — ' + m.id + ', revision ' + m.revision + ', ' + m.runtime))
  }
  versions.append(table(['Snapshot','SHA-256'], report.inputs.map(item => [item.name,item.sha256])))
  panel.append(versions)
  if (report.references.length) {
    const refs = fold('Reference evidence (' + report.references.length + ')')
    refs.append(table(['Reference','Alignment','Matches','Field codes','Assignment'],report.references.map(row => {
      const info = scientific?.assignments.find(a => a.ontology === row.id)
      return [row.name,score(row.align_d),row.n_correspondences,info?.domains.join(', ') || 'Unassigned',
        info ? info.source + (info.score != null ? ' (' + score(info.score) + ')' : '') : 'Not assessed']
    })))
    panel.append(refs)
  }
}
