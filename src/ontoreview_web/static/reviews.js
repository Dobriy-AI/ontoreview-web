import {externalChecks} from './external.js'
import {reviewProgress} from './progress.js'
import {fixReview} from './fixes.js'
import {fold,outputName} from './build.js'
import {createWorkspacePicker} from './workspace-picker.js'

// Ontology content is always text, including labels, messages and changed statements.
function node(tag, text = '', className = '') {
  const result = document.createElement(tag)
  result.textContent = text
  result.className = className
  return result
}
function button(text, action, primary = false) {
  const result = node('button', text, `or-button${primary ? ' primary' : ''}`)
  result.type = 'button'
  result.onclick = action
  return result
}
function paragraph(text) { return node('p', text, 'or-hint') }
function card(title) {
  const result = node('section', '', 'or-card or-sec')
  if (title) result.append(node('h2', title, 'or-h2'))
  return result
}
function link(text, href) {
  const result = node('a', text, 'or-button')
  result.href = href
  return result
}
function search(label, onChange) {
  const wrapper = node('label', label, 'review-field')
  const input = node('input')
  input.type = 'search'
  input.placeholder = label
  input.oninput = () => onChange(input.value)
  wrapper.append(input)
  return wrapper
}
function table(headers, rows) {
  const wrapper = node('div', '', 'table-scroll')
  wrapper.tabIndex = 0
  const table = node('table', '', 'or-table review-table')
  const head = node('thead'), heading = node('tr'), body = node('tbody')
  for (const title of headers) {
    const header = node('th', title)
    header.scope = 'col'
    heading.append(header)
  }
  head.append(heading)
  for (const values of rows) {
    const row = node('tr')
    for (const value of values) row.append(node('td', value ?? ''))
    body.append(row)
  }
  table.append(head, body)
  wrapper.append(table)
  return wrapper
}
function stats(values) {
  const result = node('dl', '', 'review-stats')
  for (const [label, value] of values) {
    const item = node('div')
    item.append(node('dt', label), node('dd', String(value)))
    result.append(item)
  }
  return result
}
function preference() {
  try { return localStorage.getItem('ontoreview.severity') || 'all' } catch { return 'all' }
}

export const views = {
  issues: ['Quality issues', 'Findings, affected terms and check coverage.'],
  compare: ['Compare', 'Compare two ontology versions by their terms and statements.'],
  interoperability: ['Interoperability', 'Assess alignment with a reference ontology.'],
  terms: ['Term database', 'Browse ontology terms and the bundled vocabulary snapshots.'],
  settings: ['Settings', 'Review preferences and service capabilities.'],
  about: ['About OntoReview', 'Ontology documentation, review and quality checks.'],
  help: ['Help', 'Upload, review and compare ontologies in your workspace.'],
}

export function createReviews({build, root, api, workspace, feedback, runAnalysis, recheck, config}) {
  let generation = 0
  let active
  let pickers = []
  let timer
  let pickerId = 0
  let chosen = {}

  function picker(label, options, value, change) {
    const wrapper = node('div', '', 'review-field')
    const id = `review-picker-${++pickerId}`
    const caption = node('span', label)
    caption.id = id + '-label'
    const control = node('div', '', 'review-picker')
    const trigger = button('', () => {})
    trigger.setAttribute('aria-haspopup', 'listbox')
    trigger.setAttribute('aria-expanded', 'false')
    trigger.setAttribute('aria-controls', id + '-options')
    trigger.setAttribute('aria-labelledby', `${caption.id} ${id}-value`)
    const text = node('span')
    text.dataset.pickerValue = ''
    text.id = id + '-value'
    trigger.append(text)
    const list = node('div')
    list.id = id + '-options'
    list.role = 'listbox'
    list.setAttribute('aria-labelledby', caption.id)
    list.hidden = true
    control.append(trigger, list)
    wrapper.append(caption, control)
    const instance = createWorkspacePicker(control, option => change(option.id))
    instance.setOptions(options, value)
    pickers.push(instance)
    wrapper.disposePicker = () => {
      instance.destroy()
      pickers = pickers.filter(current => current !== instance)
    }
    return wrapper
  }
  function runOptions(jobs) {
    return jobs.map(job => ({id: job.id, name: `${job.original_name}, ${new Date(job.created_at).toLocaleString()}`}))
  }
  function empty(text) {
    const panel = card('No ontology selected')
    panel.append(paragraph(text), link('Upload an ontology', '#build'), link('Open run history', '#history'))
    root.append(panel)
  }
  function selectedRun(jobs, profile, requested) {
    const eligible = jobs.filter(job => job.profile === profile)
    const selected = eligible.find(job => job.id === requested) || eligible.find(job => job.state === 'completed') || eligible[0]
    if (!selected) return null
    const select = picker('Assessment', runOptions(eligible), selected.id,
      id => { location.hash = `${profile === 'rules' ? 'issues' : profile}/${id}` })
    root.append(select)
    if (selected.state !== 'completed') {
      const panel = card(selected.state === 'failed' ? 'Assessment failed' : 'Assessment in progress')
      panel.dataset.featurehubPrivate = ''
      panel.append(paragraph(selected.state === 'failed'
        ? selected.error_code?.startsWith('project:') ? selected.error_code.slice(8) : 'The ontology could not be processed within the service limits. Check the file format and try again.'
        : 'This view will update when the worker finishes.'), link('Open run history', '#history'))
      root.append(panel)
      return null
    }
    return selected
  }
  async function loadResult(job) {
    return api(`/api/workspaces/${workspace()}/jobs/${job.id}/result`)
  }
  function downloads(job) {
    return link('Download JSON', `/api/workspaces/${workspace()}/jobs/${job.id}/download/result`)
  }

  function files(web,job) {
    const group = node('div','','tool-actions exported-files')
    for (const [index,file] of (web.artifacts || []).entries()) {
      const download = link(file.name, '/api/workspaces/' + workspace() + '/jobs/' + job.id + '/artifacts/' + index)
      download.download = file.name
      download.title = Math.ceil(file.bytes / 1024) + ' KB'
      if (file.name !== 'quality.html' && !file.name.includes('.patch.') && !file.name.endsWith('json')) download.classList.add('primary')
      group.append(download)
    }
    for (const note of web.notes || []) group.append(paragraph(note))
    return group
  }

  function projectSummary(web) {
    const project = web.project
    const box = node('div','','project-summary')
    box.dataset.featurehubPrivate = ''
    const files = fold('Project files (' + project.files.length + ')')
    files.append(table(['File','Role','Size'],project.files.map(file => [
      file.path,file.path === project.root ? 'Root ontology' : file.path === project.questions ? 'Competency questions' :
        project.imports.some(row => row.path === file.path) ? 'Local import' : 'Additional ontology',
      file.size.toLocaleString() + ' B',
    ])))
    if (project.imports.length) files.append(table(['Imported IRI or path','Local file'],project.imports.map(item => [item.iri,item.path])))
    const imported = web.terms.filter(t => t.imported).length
    box.append(node('strong',project.root),paragraph(project.imports.length + (project.imports.length === 1 ? ' local import loaded, ' : ' local imports loaded, ') + imported + (imported === 1 ? ' imported term.' : ' imported terms.') + ' External checks cover the root ontology.'),files)
    if (web.collection?.length) {
      const collection = fold('Collection websites (' + web.collection.length + ')')
      collection.append(table(['Ontology','Source','Terms'],web.collection.map(item => [item.title,item.path,item.terms])))
      box.append(collection)
    }
    if (web.questions?.length) {
      const passed = web.questions.filter(q => q.status === 'passed').length
      const questions = fold('Competency questions (' + passed + ' of ' + web.questions.length + ' passed)',true)
      for (const q of web.questions) {
        const row = fold(q.id + ' — ' + q.question)
        const badge = node('span',q.status,'question-status')
        badge.dataset.status = q.status
        row.querySelector('summary').append(badge)
        if (q.error) row.append(paragraph(q.error))
        if (q.total) row.append(table(q.columns.slice(0,12),q.rows),paragraph('Showing ' + q.rows.length + ' of ' + q.total + ' rows.'))
        else if (!q.error) row.append(paragraph(q.status === 'untested' ? 'No query supplied.' : 'The query returned no matches.'))
        questions.append(row)
      }
      box.append(questions)
    }
    return box
  }
  function quality(document, job, saved, reload) {
    const web = document.web || {}
    const name = document.ontology?.title || job.original_name
    const heading = card(web.revision ? 'Original assessment — ' + name : name)
    const counts = document.summary.by_severity || {}
    heading.append(stats([['Errors', counts.error || 0], ['Warnings', counts.warning || 0],
      ['Information', counts.info || 0], ['Terms', document.ontology?.terms || 0],
      ['Logical consistency', document.summary.consistent === true ? 'Consistent' : document.summary.consistent === false ? 'Inconsistent' : 'Not determined']]), downloads(job),
    button('Run current checks', async event => {
      event.currentTarget.disabled = true
      try { await runAnalysis({profile: 'rules', source_job_id: job.id, options:{build:{...build.options(),output:'check'}}}) }
      catch (error) { feedback(error.message); event.target.disabled = false }
    }))
    heading.append(button('Build from this input', () => build.use(job,web.options)))
    if (web.project) heading.append(projectSummary(web))
    if (web.options) {
      const r = web.revision
      const downloadsCard = r ? card('Revised ontology') : heading
      if (r) {
        const summary = node('div','','revision-summary')
        const text = node('div')
        text.append(node('strong',r.applied + (r.applied === 1 ? ' change applied' : ' changes applied')),
          paragraph(r.fixed.length + ' findings resolved, ' + r.new.length + ' new findings in built-in checks.'))
        summary.append(text,button('Check revised copy',async event => {
          const action = event.currentTarget
          action.disabled = true
          try { await recheck(job,web) }
          catch (error) { feedback(error.message) }
          finally { action.disabled = false }
        },true))
        const review = fold('Changes to ' + r.name)
        for (const [label,items] of [['Resolved',r.fixed],['New findings',r.new]]) {
          review.append(node('strong',label + ' (' + items.length + ')'))
          for (const item of items) review.append(paragraph(item))
        }
        downloadsCard.append(summary,review)
        if (r.converted) downloadsCard.append(paragraph('Some edits require a Turtle copy of this LinkML schema.'))
        root.append(downloadsCard)
      }
      if (web.missing?.length) {
        downloadsCard.append(node('p','Documentation requires a few more details. Add ' + web.missing.join(', ') + ' or change the metadata requirement under Documentation.','tool-note'))
      }
      if (web.options.output !== 'check' && !web.missing?.length) {
        downloadsCard.append(node('h3',outputName(web.options.output)))
      }
      const links = files(web,job)
      const quality = links.querySelector('[download="quality.html"]')
      if (quality) heading.querySelector('a').after(quality)
      if (links.childElementCount) downloadsCard.append(links)
      if (web.options.output !== 'check' && !web.missing?.length && web.artifacts?.some(a => /^(site|markdown|myst)\.zip$|^ontology\.html$/.test(a.name))) {
        downloadsCard.append(paragraph('Documentation includes built-in checks. The input report covers all selected checks.'))
      }
    }
    const savedVersion = document.tool?.version
    const currentVersion = config().engine_version
    const versionNote = savedVersion ? `Assessed with OntoReview ${savedVersion}.` : 'This report shows the original assessment.'
    const rerunNote = currentVersion && savedVersion !== currentVersion
      ? `Run current checks to save a separate assessment with OntoReview ${currentVersion}.`
      : 'Run current checks to save a separate assessment.'
    heading.append(paragraph(`${versionNote} ${rerunNote}`))
    const coverage = node('details', '', 'check-coverage')
    coverage.append(node('summary', 'Check coverage'))
    const status = {ran: 'Completed', off: 'Not run', error: 'Failed', skipped: 'Skipped'}
    coverage.append(table(['Check', 'Status', 'Scope or reason'], Object.values(document.evaluations || {}).map(check =>
      [check.title, status[check.status] || check.status,
        check.error || check.reason || check.scope || (check.rules ? `${check.rules} built-in rules.` : 'Not enabled in this saved assessment.') ])))
    for (const report of document.report?.external || []) {
      const detail = node('details', '', 'check-coverage')
      detail.append(node('summary', report.tool))
      if (report.error || report.note) detail.append(paragraph(report.error || report.note))
      if (report.metrics?.length) detail.append(table(['Metric', 'Result', 'Status'], report.metrics.map(metric =>
        [metric.title, metric.value, {ok: 'Pass', warn: 'Warning', info: 'Information', skipped: 'Skipped', error: 'Error'}[metric.status] || metric.status])))
      for (const item of report.items || []) {
        const finding = node('details', '', 'check-coverage')
        finding.append(node('summary', item.name), paragraph(item.description))
        if (item.note) finding.append(paragraph(item.note))
        if (item.affected?.length) {
          const affected = node('div')
          let shown = 100
          const more = button('Show more affected terms', () => { shown += 100; draw() })
          function draw() {
            affected.replaceChildren(table(['Affected term'], item.affected.slice(0, shown).map(iri => [iri])))
            more.hidden = shown >= item.affected.length
          }
          finding.ontoggle = () => { if (finding.open) draw() }
          finding.append(affected, more)
        }
        detail.append(finding)
      }
      coverage.append(detail)
    }
    heading.append(coverage, externalChecks({
      node, button, paragraph, table, picker, api, guest: config().isGuest,
      path: '/api/workspaces/' + workspace() + '/jobs/' + job.id + '/external',
    }))
    root.append(heading)
    if ((web.suggestions?.length || web.refinements?.length) && !web.revision) {
      const panel = card()
      const endpoint = '/api/workspaces/' + workspace() + '/jobs/' + job.id + '/drafts/'
      const drafts = config().draft_daily_limit ? {} : null
      if (drafts && !config().isGuest) {
        const batch = '/api/workspaces/' + workspace() + '/jobs/' + job.id + '/draft-batch/'
        drafts.batch = (action,body) => api(batch + action,{
          method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
        })
        drafts.request = (id,send) => api(endpoint + encodeURIComponent(id),send ? {
          method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({consent:true}),
        } : {})
      }
      if (saved.error) {
        panel.append(paragraph(saved.error))
        const retry = node('button','Retry loading review','or-button')
        retry.onclick = reload
        panel.append(retry)
      } else {
        const path = '/api/workspaces/' + workspace() + '/jobs/' + job.id + '/review'
        const progress = reviewProgress(saved,body => api(path,{
          method:'PUT',headers:{'Content-Type':'application/json'},body,
          keepalive:new TextEncoder().encode(body).length < 60000,
        }),reload)
        active = {id:job.id,progress}
        panel.append(fixReview(web, review_version => runAnalysis({profile:'rules',source_job_id:job.id,review_version}), feedback, drafts, saved, progress))
      }
      root.append(panel)
    }
    const issues = document.issues || []
    const controls = node('div', '', 'review-toolbar'), output = node('div', '', 'issue-list')
    let severity = preference(), query = ''
    const render = () => {
      const matched = issues.filter(issue => (severity === 'all' || issue.severity === severity) &&
        [issue.key, issue.title, ...(issue.elements || [])].join(' ').toLowerCase().includes(query.toLowerCase()))
      output.replaceChildren(paragraph(`${matched.length} of ${issues.length} issue types`))
      if (!matched.length) output.append(paragraph(issues.length ? 'No issues match these filters.' : 'No issues were reported by the checks that ran.'))
      for (const issue of matched) {
        const detail = node('details', '', 'or-card issue')
        const heading = node('summary')
        heading.append(node('span', issue.severity, `severity ${issue.severity}`), node('strong', issue.title), node('code', issue.key))
        detail.append(heading)
        const content = node('div', '', 'issue-content')
        const rule = document.report?.rules?.find(rule => rule.id === issue.key)
        if (rule?.description) content.append(paragraph(rule.description))
        const findings = (document.report?.findings || []).filter(finding => finding.rule === issue.key)
        const rows = findings.map(f => [[f.subject_label, f.subject].filter(Boolean).join('\n') || 'Ontology metadata', f.message])
        const included = new Set(findings.map(f => f.subject))
        for (const iri of issue.elements || []) if (!included.has(iri)) rows.push([iri, 'See evaluator details in Check coverage.'])
        content.append(paragraph(`Reported by ${(issue.found_by || []).join(', ')}. ${rows.length} findings.`))
        let shown = 100
        const findingsTable = node('div')
        const more = button('Show more affected terms', () => { shown += 100; draw() })
        function draw() {
          findingsTable.replaceChildren(table(['Affected term', 'Finding'], rows.slice(0, shown)))
          more.hidden = shown >= rows.length
        }
        draw()
        content.append(findingsTable, more)
        detail.append(content)
        output.append(detail)
      }
    }
    controls.append(picker('Severity', [{id: 'all', name: 'All severities'}, {id: 'error', name: 'Errors'},
      {id: 'warning', name: 'Warnings'}, {id: 'info', name: 'Information'}], severity, value => { severity = value; render() }),
    search('Search issues or term IRIs', value => { query = value; render() }))
    root.append(controls, output)
    render()
  }

  function pairForm(profile, jobs) {
    const candidates = jobs.filter(job => job.profile === 'rules' && job.state === 'completed')
    const panel = card(profile === 'compare' ? 'Choose versions' : 'Choose source and reference')
    if (candidates.some(job => /\.zip$/i.test(job.original_name))) panel.append(paragraph('Project comparisons and reference alignment use each root ontology.'))
    if (candidates.length < 2) {
      panel.append(paragraph('Upload and assess two ontology files to run this analysis.'), link('Upload an ontology', '#build'))
      root.append(panel)
      return
    }
    const saved = chosen[profile] || []
    let source = candidates.find(job => job.id === saved[0])?.id || candidates[profile === 'compare' ? 1 : 0].id
    let reference = candidates.find(job => job.id === saved[1])?.id || candidates[profile === 'compare' ? 0 : 1].id
    const fields = node('div', '', 'review-toolbar')
    const advanced = fold('Alignment settings')
    const alignment = node('form','','tool-grid')
    const classes = node('input')
    classes.type = 'checkbox'
    const only = node('label','','tool-tick')
    only.append(classes,'Classes only')
    for (const [key,label,value] of [
      ['tau','Minimum match strength',0.5],['c_lex','Lexical confidence',0.9],
      ['rho_sub','Subsumption weight',0.8],['gamma','Discount per hierarchy step',0.8],
      ['k_max','Maximum hierarchy steps',3],
    ]) {
      const row = node('label',label,'review-field')
      const input = node('input')
      input.type = 'number'
      input.name = key
      input.required = true
      input.min = ['rho_sub','gamma'].includes(key) ? 0.01 : 0
      input.max = key === 'k_max' ? 6 : 1
      input.step = key === 'k_max' ? 1 : 0.01
      input.value = value
      row.append(input)
      alignment.append(row)
    }
    advanced.append(only,alignment)
    const run = button(profile === 'compare' ? 'Compare versions' : 'Assess alignment', async () => {
      const body = {profile, source_job_id: source, reference_job_id: reference}
      if (profile === 'interoperability') {
        if (!alignment.checkValidity()) { advanced.open = true; alignment.reportValidity(); return }
        body.alignment = {classes_only:classes.checked}
        for (const field of alignment.elements) body.alignment[field.name] = field.valueAsNumber
      }
      run.disabled = true
      try {
        await runAnalysis(body)
      } catch (error) { feedback(error.message); run.disabled = source === reference }
    }, true)
    const change = () => { chosen[profile] = [source, reference]; run.disabled = source === reference }
    fields.append(picker(profile === 'compare' ? 'Previous version' : 'Source ontology', runOptions(candidates), source, id => { source = id; change() }),
      picker(profile === 'compare' ? 'Current version' : 'Reference ontology', runOptions(candidates), reference, id => { reference = id; change() }))
    panel.append(fields)
    panel.append(paragraph(profile === 'compare'
      ? 'Terms are matched by IRI. The report lists added, removed and modified terms and changed ontology metadata.'
      : 'Uses shared IRIs, labels, synonyms, asserted mappings and hierarchy traversal. Scores cover alignment with this reference. Full CDI and SI scores require models that are not enabled on this service.'))
    if (profile === 'interoperability') panel.append(advanced)
    panel.append(run)
    change()
    root.append(panel)
  }
  function comparison(document, job) {
    const panel = card(`${document.inputs[0].name} → ${document.inputs[1].name}`)
    panel.append(stats(Object.entries(document.summary)), downloads(job))
    if (document.web) panel.append(files(document.web,job))
    const changes = document.changes
    for (const [title, items] of [['Added terms', changes.added], ['Removed terms', changes.removed],
      ['Modified terms', changes.modified], ['Ontology metadata', changes.metadata_changes]]) {
      const section = node('details', '', 'change-group')
      section.open = items.length > 0
      section.append(node('summary', `${title} (${items.length})`))
      let shown = 100
      const output = node('div')
      const more = button('Show more changes', () => { shown += 100; draw() })
      function draw() {
        output.replaceChildren(...items.slice(0, shown).map(item => {
          const entry = node('div', '', 'change-entry')
          entry.append(node('strong', item.label), paragraph(item.iri))
          for (const [kind, statements] of [['Added', item.added], ['Removed', item.removed]]) {
            for (const [predicate, value] of statements || []) entry.append(node('p', `${kind}: ${predicate} ${value}`, 'statement'))
          }
          return entry
        }))
        more.hidden = shown >= items.length
      }
      draw()
      section.append(output, more)
      panel.append(section)
    }
    if (!Object.values(document.summary).some(Boolean) && !changes.metadata_changes.length) panel.append(paragraph('No differences were found.'))
    root.append(panel)
  }
  function interoperability(document, job) {
    const panel = card(`${document.inputs[0].name} against ${document.inputs[1].name}`)
    const summary = document.summary
    panel.append(stats([['Alignment', summary.align.toFixed(3)], ['Aligned entities', `${summary.n_aligned_entities} / ${summary.n_entities}`],
      ['Definition coverage', `${Math.round(summary.definition_coverage * 100)}%`]]),
    paragraph('Alignment is the mean weighted match strength, from 0 to 1. It is not the full CDI or SI score. Lexical matches are candidates for review, not proof of semantic equivalence.'), downloads(job))
    const output = node('div')
    const settings = document.alignment
    if (settings) {
      const info = fold('Settings used for this run')
      info.append(table(['Parameter','Value'],[
        ['Entities',settings.classes_only ? 'Classes' : 'Classes and properties'],
        ['Minimum match strength',settings.tau],['Lexical confidence',settings.c_lex],
        ['Subsumption weight',settings.rho_sub],['Discount per hierarchy step',settings.gamma],
        ['Maximum hierarchy steps',settings.k_max],
      ]))
      panel.append(info)
    }
    let query = '', shown = 100
    const more = button('Show more entities', () => { shown += 100; draw() })
    function draw() {
      const rows = document.entities.filter(item => [item.label, item.entity, item.best_target, item.method].join(' ').toLowerCase().includes(query.toLowerCase()))
      output.replaceChildren(paragraph(`${rows.length} entities`), table(['Source entity', 'Best target', 'Relation', 'Strength', 'Method'],
        rows.slice(0, shown).map(row => [row.entity, row.best_target || 'No match', row.relation, row.a_e, row.method])))
      more.hidden = shown >= rows.length
    }
    panel.append(search('Search entities or matches', value => { query = value; shown = 100; draw() }), output, more)
    draw()
    root.append(panel)
  }

  async function terms(jobs, token) {
    const candidates = jobs.filter(job => job.profile === 'rules' && job.state === 'completed')
    const options = [{id: 'bundled', name: 'Bundled reference vocabularies'}, ...runOptions(candidates)]
    let source = chosen.terms || candidates[0]?.id || 'bundled'
    if (!options.some(option => option.id === source)) source = 'bundled'
    root.append(picker('Term source', options, source, id => { chosen.terms = id; render('terms', jobs) }))
    const panel = card('Terms'), output = node('div')
    let query = '', offset = 0, requestId = 0
    let inventory = null
    if (source !== 'bundled') {
      const job = candidates.find(item => item.id === source)
      const result = await loadResult(job)
      if (token !== generation) return
      if (!result.web?.terms) {
        panel.append(paragraph('This older run has no term index. Build it from the saved ontology file.'),
          button('Build term index', async event => {
            const trigger = event.currentTarget
            trigger.disabled = true
            try { await runAnalysis({profile: 'rules', source_job_id: source}); chosen.terms = '' }
            catch (error) { feedback(error.message); trigger.disabled = false }
          }, true))
        root.append(panel)
        return
      }
      inventory = result.web.terms
    }
    const pager = node('div', '', 'review-toolbar')
    const previous = button('Previous', () => { offset = Math.max(0, offset - 100); draw() })
    const next = button('Next', () => { offset += 100; draw() })
    pager.append(previous, next)
    async function draw() {
      const id = ++requestId
      try {
        let rows, total
        if (inventory) {
          const matched = inventory.filter(item => [item.label, item.iri, item.definition].join(' ').toLowerCase().includes(query.toLowerCase()))
          total = matched.length
          rows = matched.slice(offset, offset + 100).map(item => [item.label, item.iri, item.kind.replaceAll('_', ' '), item.definition || '', [item.imported ? 'Imported' : '',item.deprecated ? 'Deprecated' : ''].filter(Boolean).join(', ')])
        } else {
          const data = await api(`/api/terms?q=${encodeURIComponent(query)}&offset=${offset}`)
          if (id !== requestId || token !== generation) return
          total = data.total
          rows = data.terms.map(item => [item.labels.join(', '), item.iri, item.types.map(type => type.split(/[#/]/).at(-1)).join(', '), item.ontology, item.deprecated ? 'Deprecated' : ''])
        }
        output.replaceChildren(paragraph(total ? `${offset + 1} to ${Math.min(offset + 100, total)} of ${total} terms` : 'No terms match this search.'),
          table(['Label', 'IRI', 'Kind', inventory ? 'Definition' : 'Vocabulary', 'Status'], rows))
        previous.disabled = offset === 0
        next.disabled = offset + 100 >= total
      } catch (error) { if (token === generation && id === requestId) feedback(error.message) }
    }
    panel.append(search('Search labels, IRIs or definitions', value => {
      query = value; offset = 0; ++requestId; clearTimeout(timer); timer = setTimeout(draw, 200)
    }), output, pager)
    root.append(panel)
    await draw()
  }
  function information(view) {
    const panel = card(views[view][0])
    if (view === 'settings') {
      const form = node('div')
      build.settings(form,feedback)
      panel.append(form,node('h3','Display and service'),picker('Default issue filter on this browser', [{id: 'all', name: 'All severities'}, {id: 'error', name: 'Errors'},
        {id: 'warning', name: 'Warnings'}, {id: 'info', name: 'Information'}], preference(), value => {
        try { localStorage.setItem('ontoreview.severity', value); feedback('Review preference saved on this browser') }
        catch { feedback('This browser does not allow saved preferences') }
      }), paragraph('This filter affects the display only.'),
      table(['Capability', 'Current setting'], [['Quality checks', 'Built-in rules, OntoCheck, IRI checks, ROBOT and HermiT or ELK'], ['Imports', 'Not loaded'],
        ['Comparison', 'IRI matching and statement changes'], ['Interoperability', 'Local reference alignment'],
        ['AI drafts', !config().draft_daily_limit ? 'Unavailable' : config().isGuest ? 'Sign in for optional drafts' :
          'OpenAI, up to ' + config().draft_daily_limit + ' requests per day. Only after you confirm the preview.'],
        ['External checks', 'Preview and approve each request in Quality issues'], ['Full CDI and SI', 'Unavailable'], ['Upload limit', `${Math.round(config().max_upload_bytes / 1024 / 1024)} MiB per file`],
        ['Saved results', 'Retained until deleted from run history']]))
    } else if (view === 'about') {
      panel.append(paragraph(`OntoReview ${config().engine_version || ''} provides the assessment, comparison and alignment engines.`),
        paragraph('The hosted service adds accounts, shared workspaces, saved results and isolated execution.'),
        link('OntoReview source', 'https://github.com/sensein/ontoreview'), link('Web service source', 'https://github.com/Dobriy-AI/ontoreview-web'),
        paragraph(`Engine revision: ${config().engine_revision || 'Loading'}`))
      panel.append(document.getElementById('app-about-links').content.cloneNode(true))
    } else {
      for (const [title, text] of [
        ['Build', 'Choose an RDF file, a self-contained LinkML schema or a ZIP. If your file is greyed out, choose All files before opening the picker. ZIP files up to 50 MiB with up to 2,000 entries open in your browser. Only selected files are uploaded. You can also reuse a saved input. Choose a quality report, website, single HTML file, Markdown or MyST project. Remote imports stay off.'],
        ['Local projects', 'Open a ZIP and choose Review a project with local imports. Select a root RDF file, local dependencies and optionally one competency question file. Up to 20 files share the 10 MiB limit. Match imports by ontology IRI, version IRI, relative path or a custom alias. For a collection, enable its index and choose Website. Add language codes under Documentation.'],
        ['Quality issues', 'Choose a saved run, filter by severity or search a term IRI. Expand an issue to read the findings and affected terms. Check coverage shows exactly which evaluators ran.'],
        ['External checks', 'Sign in and expand External checks in a quality report. Preview the provider and data, then approve one request. OOPS! receives the root ontology. Other checks send the selected IRI or contact the selected address. Results are private to you.'],
        ['Review fixes', 'Select safe changes, fill in missing values or inspect the proposed additions and removals. Download the revised ontology, patch and record. The original stays in your workspace.'],
        ['Resume a review', 'Choose Resume review in Run history to return to your last edit. Decisions and kept drafts are private to you. Ignore hides a finding on this run. Ignore in future builds remembers matching suggestions for this ontology in this workspace. Use Show ignored and Restore to undo it.'],
        ['AI drafts', 'Sign in and open Review fixes. Draft a description, definition, domain or range, or refine an existing definition. Select up to five fields and preview each context before sending it to OpenAI. You can stop between requests. Reopen the review to find completed drafts. Edit and accept each change separately. Every request counts towards the daily limit, including failed attempts.'],
        ['Documentation', 'Select Build from this input on a saved report to reuse its source and settings. Documentation needs a title, description, license and creators by default. Change this in Documentation settings.'],
        ['Compare', 'Upload and assess both versions, then choose the previous and current runs. The comparison is saved in run history.'],
        ['Interoperability', 'Upload and assess a source and a reference ontology. Inspect alignment strengths and the evidence behind each match. The hosted profile does not calculate full CDI or SI scores.'],
        ['Term database', 'Browse the terms extracted from your ontology or search the bundled reference vocabularies. Older runs can build their term index from the saved input.'],
        ['Organisations and history', 'Choose a workspace in the sidebar. Its members share the saved runs. Delete removes that run and its files. Comparisons keep their own input snapshots, so delete those runs too when removing all copies of an ontology.'],
      ]) panel.append(node('h3', title), paragraph(text))
    }
    root.append(panel)
  }
  async function render(view, jobs = [], requested = '') {
    if (active && view === 'issues' && (!requested || requested === active.id)) return
    const token = ++generation
    if (active && !await active.progress.flush()) return
    if (token !== generation) return
    active?.progress.dispose()
    active = null
    clearTimeout(timer)
    pickers.forEach(picker => picker.destroy())
    pickers = []
    root.replaceChildren()
    if (!views[view]) return
    if (['settings', 'about', 'help'].includes(view)) { information(view); return }
    if (!workspace()) { empty('Sign in to access your workspace and saved results.'); return }
    if (view === 'terms') { await terms(jobs, token); return }
    if (view !== 'issues') pairForm(view, jobs)
    const profile = view === 'issues' ? 'rules' : view
    // A bookmarked review can be older than the first page of history.
    if (view === 'issues' && requested && !jobs.some(j => j.id === requested)) {
      // Resolve the workspace history first. A short page already covers every run.
      if (jobs.length < 50 || !/^[0-9a-f-]{36}$/.test(requested)) {
        empty('This assessment is unavailable in this workspace.')
        return
      }
      try {
        const requestedJob = await api('/api/workspaces/' + workspace() + '/jobs/' + requested)
        if (token !== generation) return
        if (requestedJob.profile !== profile) { empty('Choose an ontology assessment.'); return }
        jobs = [requestedJob,...jobs]
      } catch (error) {
        if (token === generation) empty(error.message)
        return
      }
    }
    const job = selectedRun(jobs, profile, requested)
    if (!job) {
      if (view === 'issues' && !jobs.some(job => job.profile === 'rules')) empty('Upload an ontology to see its quality issues here.')
      return
    }
    const loading = paragraph('Loading saved results…')
    root.append(loading)
    try {
      const document = await loadResult(job)
      if (token !== generation) return
      let saved
      if (view === 'issues' && (document.web?.suggestions?.length || document.web?.refinements?.length) && !document.web.revision) {
        try {
          saved = await api('/api/workspaces/' + workspace() + '/jobs/' + job.id + '/review')
        } catch (error) { saved = {error:error.message} }
        if (token !== generation) return
      }
      const reload = () => {
        active?.progress.dispose()
        active = null
        render(view,jobs,job.id)
      }
      loading.remove()
      if (view === 'issues') quality(document, job, saved, reload)
      else if (view === 'compare') comparison(document, job)
      else interoperability(document, job)
    } catch (error) { if (token === generation) { loading.textContent = error.message; feedback(error.message) } }
  }
  return {render, flush:() => active?.progress.flush() ?? true,
    dirty:() => active?.progress.dirty() ?? false,
    reset() { active?.progress.dispose(); active = null; chosen = {}; ++generation }}

}
