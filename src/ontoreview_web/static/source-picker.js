// Leave the native picker unrestricted by default. Some macOS file dialogs
// disable Turtle files even when .ttl is explicitly listed in "accept".
const fallbackFormats = {
  '.ttl':'turtle', '.owl':'xml', '.rdf':'xml', '.xml':'xml', '.nt':'nt',
  '.n3':'n3', '.jsonld':'json-ld', '.yaml':'linkml', '.yml':'linkml',
}
const labels = {
  turtle:'Turtle', xml:'RDF/XML', nt:'N-Triples', n3:'N3',
  'json-ld':'JSON-LD', linkml:'LinkML YAML',
}
const suffix = name => name.match(/\.[^.]+$/)?.[0].toLowerCase() || ''
const basename = path => path.split('/').pop()
const maxZipBytes = 50 * 1024 * 1024
const maxEntries = 2000
class EntryLimitError extends Error {}

async function listArchive(file, formats) {
  const {ZipReader, BlobReader} = await import('./vendor/zip-reader.js')
  const reader = new ZipReader(new BlobReader(file), {
    useWebWorkers:false, filenameValidation:'balanced', checkSignature:true,
  })
  const entries = [], questions = []
  let count = 0
  try {
    for await (const entry of reader.getEntriesGenerator()) {
      if (++count > maxEntries) throw new EntryLimitError()
      const path = entry.filename
      if (entry.directory || entry.symlink || path.split('/').includes('__MACOSX') ||
          basename(path).startsWith('._') || /[\\\x00-\x1f]/.test(path)) continue
      const ext = suffix(basename(path))
      if (formats[ext]) entries.push(entry)
      if (['.yaml','.yml','.json','.csv','.tsv','.sparql','.rq'].includes(ext) &&
          basename(path).toLowerCase() !== 'ontoreview-project.json') questions.push(entry)
    }
    return {reader,entries,questions}
  } catch (error) {
    await reader.close()
    throw error
  }
}

// Enforce the limit on the actual stream as well as the ZIP directory size.
// No file or path from the archive is ever written to local storage.
async function extract(entry, maxBytes) {
  let size = 0
  const parts = []
  await entry.getData(new WritableStream({
    write(chunk) {
      size += chunk.byteLength
      if (size > maxBytes || size > entry.uncompressedSize) throw new Error('Invalid size')
      parts.push(chunk)
    },
  }), {checkSignature:true, useWebWorkers:false})
  if (!size || size !== entry.uncompressedSize) throw new Error('Invalid size')
  return new File(parts, basename(entry.filename))
}

export const projectType = 'application/vnd.ontoreview.project'

async function pack(name,root,files,questions,collection,maxBytes) {
  const members = files.map(({entry,iri}) => ({path:entry.filename,size:entry.uncompressedSize,iri}))
  const header = JSON.stringify({root,files:members,questions,collection}) + '\n'
  const parts = [header]
  let total = new Blob(parts).size
  for (const {entry} of files) {
    total += entry.uncompressedSize
    if (total > maxBytes || files.length > 20) throw new Error('Choose up to 20 files within the project upload limit.')
    parts.push(await extract(entry,maxBytes))
  }
  return new File(parts,name,{type:projectType})
}

export async function revisedProject(blob,project,maxBytes) {
  const archive = await listArchive(blob,fallbackFormats)
  try {
    const entries = [...archive.entries,...archive.questions]
    const files = project.files.map(member => ({
      entry:entries.find(e => e.filename === member.path),iri:member.iri,
    }))
    return await pack('ontology-v1.zip',project.root,files,project.questions,project.collection,maxBytes)
  } finally { await archive.reader.close() }
}

export function createSourcePicker() {
  const el = id => document.getElementById(id)
  const input = el('ontology'), filter = el('file-filter')
  const member = el('archive-file'), format = el('source-format')
  const status = el('source-status')
  const mode = el('project-mode'), group = el('project-files'), list = el('project-members')
  const questions = el('project-cq'), collection = el('project-collection')
  const state = new Map()
  const rdf = entry => formats[suffix(entry.filename)] && formats[suffix(entry.filename)] !== 'linkml'
  function selection() {
    const files = [], root = selectedEntry()
    for (const [entry,{tick,alias}] of state) {
      if (entry === root || tick.checked) files.push({entry,iri:alias.value.trim()})
    }
    const question = archive.questions[questions.value]
    if (question) files.push({entry:question,iri:''})
    return {files,question,root}
  }
  function manifest() {
    const {files,question,root} = selection()
    const size = files.reduce((total,row) => total + row.entry.uncompressedSize,0)
    const units = size < 1024 ? size + ' B' : size < 1048576 ? (size/1024).toFixed(1) + ' KiB' : (size/1048576).toFixed(2) + ' MiB'
    el('project-total').textContent = files.length + ' of 20 files selected, ' + units
    if (!root || !rdf(root)) return message('Choose a root RDF ontology.',true)
    if (files.length > 20 || size > maxBytes) return message('Select up to 20 files within the combined upload limit.',true)
    if (question?.uncompressedSize > 131072) return message('The question file exceeds 128 KiB.',true)
    if (files.some(({entry})=>entry.encrypted || !entry.uncompressedSize)) return message('Choose nonempty, unencrypted files.',true)
    if (new Set(files.map(({entry})=>entry.filename.normalize().toLowerCase())).size !== files.length)
      return message('Two selected paths match. Give each file a unique name.',true)
    const aliases = files.map(f=>f.iri).filter(Boolean)
    if (new Set(aliases).size !== aliases.length) return message('An import IRI can only identify one file.',true)
    message('Only the listed selections will be uploaded. Remote imports stay off.')
  }
  function renderProject() {
    const root = selectedEntry()
    const rows = []
    for (const entry of archive.entries.filter(rdf)) {
      if (!state.has(entry)) {
        const tick = document.createElement('input'), alias = document.createElement('input')
        tick.type = 'checkbox'
        alias.type = 'text'
        alias.placeholder = 'Import IRI alias (optional)'
        alias.maxLength = 1024
        alias.setAttribute('aria-label','Import IRI alias for ' + entry.filename)
        alias.oninput = manifest
        tick.onchange = () => {
          state.get(entry).selected = tick.checked
          alias.hidden = !tick.checked
          manifest()
        }
        state.set(entry,{tick,alias,selected:false})
      }
      const {tick,alias,selected} = state.get(entry)
      const row = document.createElement('div')
      const label = document.createElement('label')
      tick.checked = entry === root || selected
      tick.disabled = entry === root
      alias.hidden = !tick.checked
      label.className = 'tool-tick'
      label.append(tick,(entry === root ? 'Root: ' : '') + entry.filename)
      row.append(label,alias)
      if (entry === root) rows.unshift(row)
      else rows.push(row)
    }
    list.replaceChildren(...rows)
    manifest()
  }
  mode.onchange = describe
  questions.onchange = manifest
  let formats = fallbackFormats, maxBytes, archive, generation = 0
  function message(text, error = false) {
    status.textContent = text
    status.classList.toggle('error', error)
    input.setCustomValidity(error ? text : '')
  }
  function show(field, enabled) {
    field.parentElement.hidden = !enabled
    field.disabled = input.disabled || !enabled
  }
  function syncFilter() {
    if (filter.value === 'all') input.removeAttribute('accept')
    else input.accept = [...Object.keys(formats), '.zip', 'text/turtle', 'application/rdf+xml',
      'application/ld+json', 'application/zip'].join(',')
  }
  function clear() {
    generation++
    archive?.reader.close()
    archive = null
    mode.checked = collection.checked = false
    show(mode,false)
    group.hidden = group.disabled = true
    list.replaceChildren()
    state.clear()
    questions.replaceChildren()
    member.replaceChildren()
    show(member,false)
    show(format,false)
    message('')
  }
  function selectedEntry() {
    return member.value === '' ? null : archive?.entries[Number(member.value)]
  }
  function describe() {
    const project = archive && mode.checked
    group.hidden = group.disabled = !project
    el('archive-label').textContent = project ? 'Root ontology' : 'File inside ZIP'
    for (const option of member.options) {
      option.disabled = Boolean(project && option.value && !rdf(archive.entries[option.value]))
    }
    if (project) {
      show(format,false)
      return renderProject()
    }
    const entry = selectedEntry()
    const file = input.files[0]
    const name = entry ? basename(entry.filename) : file.name
    show(format,false)
    if (archive && !entry) {
      message('Choose one ontology from the ZIP. Only that file will be uploaded.')
      return
    }
    if (entry?.encrypted) return message('Choose an unencrypted file or unzip it first.',true)
    const size = entry ? entry.uncompressedSize : file.size
    if (!size) return message('This file is empty. Choose another file.',true)
    if (size > maxBytes) return message('This ontology exceeds the ' + maxBytes/1048576 + ' MiB upload limit.',true)
    const detected = formats[suffix(name)]
    format.value = detected || ''
    show(format,true)
    if (!detected) {
      message('Choose the format of this ontology. Images, PDFs and other documents cannot be reviewed.')
    } else {
      message(archive ? 'Only the selected file will be uploaded.' : '')
    }
  }
  filter.onchange = syncFilter
  member.onchange = describe
  format.onchange = () => {
    const name = selectedEntry()?.filename || input.files[0]?.name
    if (!name) return
    if (format.value && format.value !== formats[suffix(name)]) {
      message('The upload will use ' + extensionFor(format.value) + '. Your local file stays unchanged.')
    } else {
      message(archive ? 'Only the selected file will be uploaded.' : '')
    }
  }
  function extensionFor(value) {
    return Object.keys(formats).find(ext => formats[ext] === value)
  }
  input.onchange = async () => {
    clear()
    const file = input.files[0]
    if (!file) return
    if (suffix(file.name) !== '.zip') return describe()
    if (file.size > maxZipBytes) return message('Choose a ZIP of 50 MiB or less, or unzip it first.',true)
    const token = generation
    message('Reading ZIP…')
    input.setCustomValidity('Wait for the ZIP to open.')
    try {
      const result = await listArchive(file,formats)
      if (token !== generation) { await result.reader.close(); return }
      archive = result
      if (!archive.entries.length) return message('No supported ontology or schema was found in this ZIP.',true)
      if (archive.entries.length > 1) member.add(new Option('Choose a file',''))
      archive.entries.forEach((entry,index) => member.add(new Option(entry.filename,String(index))))
      show(mode,archive.entries.some(rdf))
      el('project-cq-label').hidden = !archive.questions.length
      questions.add(new Option('No questions',''))
      archive.questions.forEach((entry,index) => questions.add(new Option(entry.filename,String(index))))
      show(member,true)
      describe()
    } catch (error) {
      if (token !== generation) return
      message(error instanceof EntryLimitError
        ? 'This ZIP has more than 2,000 entries. Unzip it and select the ontology directly.'
        : 'Could not open this ZIP. Check the archive or unzip it and select the ontology directly.',true)
    }
  }
  return {
    configure(available,limit) {
      maxBytes = limit
      if (available) formats = available
      syncFilter()
      format.replaceChildren(new Option('Choose the ontology format',''))
      for (const [value,label] of Object.entries(labels)) {
        const extensions = Object.keys(formats).filter(ext => formats[ext] === value)
        if (extensions.length) format.add(new Option(label + ' (' + extensions.join(', ') + ')',value))
      }
    },
    setActive(active) {
      el('file-source').hidden = input.disabled = !active
      group.disabled = !active || group.hidden
      for (const field of [member,format,mode]) field.disabled = !active || field.parentElement.hidden
    },
    reset() { input.value = ''; clear() },
    async selectedFile() {
      const token = generation
      let file = input.files[0]
      if (file && archive && mode.checked) {
        const {files,question,root} = selection()
        try {
          const project = await pack(file.name,root.filename,files,question?.filename || '',collection.checked,maxBytes)
          return generation === token ? project : null
        } catch {
          message('Could not read the selected project files. Check sizes and ZIP integrity.',true)
          return null
        }
      }
      if (!file || !format.value) return null
      if (archive) {
        try {
          file = await extract(selectedEntry(),maxBytes)
        } catch {
          if (token === generation) message('Could not read this file. Check the ZIP or extract the ontology first.',true)
          return null
        }
      }
      if (token !== generation) return null
      if (formats[suffix(file.name)] === format.value) return file
      const ext = extensionFor(format.value)
      const name = file.name.replace(/\.txt$/i,'')
      return new File([file],formats[suffix(name)] === format.value ? name : name + ext)
    },
  }
}
