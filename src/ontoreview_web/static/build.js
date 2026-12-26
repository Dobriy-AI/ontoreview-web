import {createSourcePicker} from './source-picker.js'

// Hosted bindings for OntoReview's Build and Settings screens.
const el = id => document.getElementById(id)
const storageKey = 'ontoreview.build.v1'
const outputs = {
  check: ['Quality check only', 'Inspect findings and review suggested fixes.', 'Report', 'Run checks'],
  site: ['Website', 'Searchable documentation to download or publish on GitHub Pages.', 'ZIP', 'Build website'],
  single: ['Single HTML file', 'Share a self-contained, portable document.', 'HTML', 'Build HTML'],
  markdown: ['Markdown', 'Editable pages for a repository or documentation site.', 'ZIP', 'Export Markdown'],
  myst: ['MyST / Sphinx', 'Pages and project files ready for Sphinx.', 'ZIP', 'Export MyST'],
}
export const outputName = value => outputs[value]?.[0] || 'Quality check only'
export function node(tag, text = '', className = '') {
  const part = document.createElement(tag)
  part.className = className
  part.textContent = text
  return part
}
export function choice(items, value) {
  const select = node('select')
  for (const [key,label] of items) select.add(new Option(label,key))
  select.value = value
  return select
}
export function fold(title, open = false) {
  const group = node('details', '', 'option-group')
  group.open = open
  group.append(node('summary', title))
  return group
}

function controls(root, config, catalog, forBuild) {
  root.replaceChildren()
  const checks = fold('Quality checks', forBuild)
  const rules = fold('Built-in rules (' + Object.keys(catalog).length + ')')
  const content = fold('Ontology content')
  const docs = fold('Documentation')
  const appearance = fold('Appearance and graph')
  const sections = fold('Document sections')
  const ui = config.ui ||= {}
  config.rules ||= {}
  config.sections ||= {}
  function toggle(parent, key, label, owner = config) {
    const row = node('label', '', 'tool-tick')
    const field = node('input')
    field.type = 'checkbox'
    field.name = key
    field.checked = owner[key] ?? true
    field.onchange = () => { owner[key] = field.checked }
    row.append(field, label)
    parent.append(row)
  }
  function select(parent, key, label, items, owner = config) {
    const row = node('label', label, 'review-field')
    const field = choice(Object.entries(items), owner[key] ?? Object.keys(items)[0])
    field.name = key
    field.onchange = () => { owner[key] = field.value }
    row.append(field)
    parent.append(row)
  }
  select(checks,'reasoner','Logical consistency',{hermit:'HermiT',elk:'ELK',off:'Off'})
  const switches = node('div','','tick-grid')
  toggle(switches,'robot','ROBOT report')
  toggle(switches,'iri_checks','IRI checks')
  toggle(switches,'ontocheck','OntoCheck')
  checks.append(switches,node('p','This assessment runs offline. You can preview and approve external checks separately in the report.','or-hint'))
  rules.append(node('p','Override severity or turn off individual rules for this assessment.','or-hint'))
  for (const [id,rule] of Object.entries(catalog)) {
    const row = node('label','','rule-row')
    const text = node('span')
    text.append(node('strong',id + '  ' + rule.title),node('span',rule.description,'or-hint'))
    const field = choice([['','Default (' + rule.severity + ')'],['error','Error'],['warning','Warning'],['info','Information'],['off','Off']],config.rules[id] || '')
    field.name = id
    field.onchange = () => { if (field.value) config.rules[id] = field.value
      else delete config.rules[id] }
    row.append(text,field)
    rules.append(row)
  }
  toggle(content,'include_individuals','Include individuals')
  toggle(content,'include_annotation_properties','Include annotation properties')
  toggle(content,'include_used_annotation_properties','Include undeclared annotations in use')
  toggle(content,'include_external','Include external terms')
  const language = node('input')
  language.name = 'language'
  language.value = config.language || 'en'
  language.maxLength = 12
  language.pattern = '[a-z]{2,3}(-[a-zA-Z0-9]{2,8})?'
  language.required = true
  const lang = node('label','Preferred language code (e.g. en or de)','review-field')
  lang.append(language)
  const extras = node('input')
  extras.name = 'additional_languages'
  extras.placeholder = 'de, fr, es'
  extras.value = (config.additional_languages || []).join(', ')
  extras.maxLength = 54
  const additional = node('label','Additional website languages','review-field')
  additional.append(extras,node('span','Up to four language codes. Pages use labels available in the ontology.','or-hint'))
  function updateLanguages() {
    config.language = language.value
    const values = extras.value.split(',').map(value => value.trim()).filter(Boolean)
    const valid = values.length <= 4 && values.every(value => new RegExp('^' + language.pattern + '$').test(value)) &&
      new Set([config.language,...values].map(code => code.toLowerCase())).size === values.length + 1
    extras.setCustomValidity(valid ? '' : 'Enter up to four distinct language codes, separated by commas.')
    config.additional_languages = valid ? values : []
  }
  language.oninput = extras.oninput = updateLanguages
  docs.append(lang,additional)
  select(docs,'layout','Website layout',{single:'Single page',multi:'Multiple pages'})
  toggle(docs,'require_metadata','Require title, description, license and creators')
  toggle(docs,'standalone','Include standalone HTML in the website')
  toggle(docs,'llm','Include machine-readable files in the website')
  for (const [key,label] of Object.entries({introduction:'Introduction',metadata:'Metadata',overview:'Overview',graph:'Class diagram',namespaces:'Namespaces',terms:'Terms',provenance:'Provenance',citation:'Citation',serializations:'RDF downloads'})) {
    toggle(sections,key,label,config.sections)
  }
  const style = node('div','','tool-grid')
  select(style,'font','Typeface',{serif:'Serif',sans:'Sans serif'},ui)
  select(style,'width','Page width',{wide:'Wide',normal:'Normal'},ui)
  select(style,'term_index','Term index',{sidebar:'Sidebar',section:'Section',both:'Both',none:'None'},ui)
  select(style,'graph_notation','Diagram',{vowl:'VOWL circles',uml:'UML boxes'},ui)
  select(style,'graph_layout','Graph layout',{auto:'Automatic',hierarchy:'Hierarchy',force:'Force-directed',concentric:'Concentric'},ui)
  const accent = node('input')
  accent.type = 'color'
  accent.value = ui.accent || '#1d4f91'
  accent.oninput = () => { ui.accent = accent.value }
  const color = node('label','Link colour','review-field')
  color.append(accent)
  style.append(color)
  appearance.append(style)
  toggle(appearance,'section_numbers','Number sections',ui)
  const expanded = node('div')
  ui.sidebar_expanded ??= false
  toggle(expanded,'sidebar_expanded','Expand sidebar term lists',ui)
  appearance.append(expanded)
  toggle(appearance,'graph_individuals','Show individuals',ui)
  toggle(appearance,'graph_property_edges','Show property edges',ui)
  root.append(checks)
  if (Object.keys(catalog).length) root.append(rules)
  root.append(content,docs,appearance,sections)
  return () => {
    const check = forBuild && config.output === 'check'
    const html = ['site','single'].includes(config.output)
    docs.hidden = sections.hidden = check
    appearance.hidden = forBuild && !html
    for (const key of ['layout','standalone','llm']) docs.querySelector('[name="'+key+'"]').closest('label').hidden = forBuild && config.output !== 'site'
    if (check && !language.validity.valid) config.language = language.value = 'en'
    language.disabled = check
    extras.disabled = additional.hidden = forBuild && config.output !== 'site'
    if (extras.disabled) {
      extras.setCustomValidity('')
      config.additional_languages = []
    } else updateLanguages()
  }
}

export function createBuild() {
  let catalog = {}, defaults = {}, config = {}, refresh
  const saved = el('saved-input')
  const picker = createSourcePicker()
  const setSource = useSaved => {
    picker.setActive(!useSaved)
    el('saved-source').hidden = saved.disabled = !useSaved
    el('source-new').setAttribute('aria-pressed', String(!useSaved))
    el('source-saved').setAttribute('aria-pressed', String(useSaved))
  }
  el('source-new').onclick = () => setSource(false)
  el('source-saved').onclick = () => setSource(true)
  function selectOutput() {
    for (const input of el('outputs').querySelectorAll('input')) {
      input.checked = config.output === input.value
      input.closest('label').classList.toggle('or-sel',input.checked)
    }
    refresh()
    el('upload-button').textContent = el('build-submit').textContent = outputs[config.output][3]
  }
  for (const [id,[title,description,tag]] of Object.entries(outputs)) {
    const row = node('label','','or-opt')
    const input = node('input')
    input.type = 'radio'
    input.name = 'output'
    input.value = id
    input.onchange = () => { config.output = id; selectOutput() }
    const text = node('span')
    text.append(node('span',title,'or-label'),node('span',description,'or-hint'))
    row.append(input,text,node('span',tag,'or-tag'))
    el('outputs').append(row)
  }
  function setup() {
    config = structuredClone(defaults)
    config.output = 'check'
    refresh = controls(el('run-options'),config,catalog,true)
    selectOutput()
  }
  function settings(container,feedback) {
    const form = node('form','','settings-form')
    const draft = structuredClone(defaults)
    form.append(node('p','Set defaults for new runs on this browser. You can change them for any build.','or-hint'))
    const options = node('div')
    controls(options,draft,catalog,false)
    const buttons = node('div','','tool-actions')
    const save = node('button','Save defaults','or-button primary')
    const reset = node('button','Reset defaults','or-button')
    reset.type = 'button'
    buttons.append(save,reset)
    form.append(options,buttons)
    form.onsubmit = event => {
      event.preventDefault()
      try {
        localStorage.setItem(storageKey,JSON.stringify(draft))
        defaults = structuredClone(draft)
        setup()
        feedback('Build defaults saved on this browser.')
      } catch { feedback('This browser does not allow saved preferences.') }
    }
    reset.onclick = () => {
      try { localStorage.removeItem(storageKey) } catch { /* Optional storage */ }
      defaults = {}
      setup()
      container.replaceChildren()
      settings(container,feedback)
      feedback('Default build settings restored.')
    }
    container.append(form)
  }
  return {
    settings,
    init(data, maxBytes) {
      catalog = data.rules || {}
      picker.configure(data.formats, maxBytes)
      for (const input of el('outputs').querySelectorAll('input')) {
        const name = data.outputs?.[input.value]
        if (name) {
          outputs[input.value][0] = name
          input.closest('label').querySelector('.or-label').textContent = name
        }
      }
      try { defaults = JSON.parse(localStorage.getItem(storageKey)) || data.defaults || {} } catch { defaults = data.defaults || {} }
      setup()
    },
    options: () => structuredClone(config),
    savedId: () => saved.disabled ? '' : saved.value,
    selectedFile: picker.selectedFile,
    reset() { picker.reset(); saved.value = ''; setSource(false) },
    busy(active) { el('upload-button').disabled = el('assessment-controls').disabled = active },
    history(jobs) {
      const current = saved.value
      const runs = jobs.filter(j => j.profile === 'rules' && j.state === 'completed')
      saved.replaceChildren(new Option(runs.length ? 'Select an earlier run' : 'No completed runs yet',''))
      for (const run of runs) saved.add(new Option(run.original_name + ' — ' + new Date(run.created_at).toLocaleString(),run.id))
      if (runs.some(j => j.id === current)) saved.value = current
    },
    use(job, options) {
      config = structuredClone(options || defaults)
      config.output ||= 'check'
      refresh = controls(el('run-options'),config,catalog,true)
      selectOutput()
      saved.value = job.id
      setSource(true)
      location.hash = 'build'
    },
  }
}
