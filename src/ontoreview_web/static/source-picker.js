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
  const entries = []
  let count = 0
  try {
    for await (const entry of reader.getEntriesGenerator()) {
      if (++count > maxEntries) throw new EntryLimitError()
      const path = entry.filename
      if (entry.directory || entry.symlink || path.split('/').includes('__MACOSX') ||
          basename(path).startsWith('._') || /[\\\x00-\x1f]/.test(path)) continue
      if (formats[suffix(basename(path))]) entries.push(entry)
    }
    return {reader,entries}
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

export function createSourcePicker() {
  const el = id => document.getElementById(id)
  const input = el('ontology'), filter = el('file-filter')
  const member = el('archive-file'), format = el('source-format')
  const status = el('source-status')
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
    member.replaceChildren()
    show(member,false)
    show(format,false)
    message('')
  }
  function selectedEntry() {
    return member.value === '' ? null : archive?.entries[Number(member.value)]
  }
  function describe() {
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
      for (const field of [member,format]) field.disabled = !active || field.parentElement.hidden
    },
    reset() { input.value = ''; clear() },
    async selectedFile() {
      const token = generation
      let file = input.files[0]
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
