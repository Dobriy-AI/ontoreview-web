// Only this module contacts GitHub. Authentication lasts for this document.
const github = 'https://api.github.com'
const marker = tree => 'Publish OntoReview website\n\nOntoReview-Tree: ' + tree
const validRepository = /^[a-z\d][a-z\d-]{0,38}\/[a-z\d._-]{1,100}$/i

export function target(repository, branch) {
  repository = repository.trim().replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/i,'')
  if (!validRepository.test(repository) || ['.','..'].includes(repository.split('/')[1])) {
    throw new Error('Choose a repository or enter its GitHub address in owner/repository format.')
  }
  if (!/^[a-z\d][a-z\d._-]{0,99}$/i.test(branch) || branch.includes('..') ||
      branch.endsWith('.') || branch.endsWith('.lock') || branch === 'HEAD') {
    throw new Error('Use a simple branch name such as gh-pages, with no slashes or spaces.')
  }
  const [owner,name] = repository.split('/')
  const domain = owner.toLowerCase() + '.github.io'
  return {repository,branch,name,owner,url:'https://' + domain + '/' +
    (domain === name.toLowerCase() ? '' : name + '/')}
}

export async function siteFiles(archive) {
  const {ZipReader,BlobReader} = await import('./vendor/zip-reader.js')
  const reader = new ZipReader(new BlobReader(archive),{useWebWorkers:false,checkSignature:true})
  const files = [], paths = new Set()
  let total = 0
  try {
    for await (const entry of reader.getEntriesGenerator()) {
      const path = entry.filename
      if (entry.directory || path.split('/').at(-1) === '.ontoreview-build') continue
      const parts = path.split('/')
      if (entry.symlink || entry.encrypted || paths.has(path.toLowerCase()) ||
          parts.some(part => !part || part === '..' || part === '.' ||
            /^\.git(hub|modules|attributes)?$/i.test(part.trimEnd().replace(/\.+$/,''))) ||
          /[\\\x00-\x1f]/.test(path) || path.length > 512) {
        throw new Error('Unexpected file in this website. Build the documentation again.')
      }
      paths.add(path.toLowerCase())
      const chunks = []
      const limit = 48 * 1024 * 1024
      if (paths.size > 2000 || total + entry.uncompressedSize > limit) {
        throw new Error('This website is too large for browser publishing. Download site.zip instead.')
      }
      if (entry.uncompressedSize) {
        await entry.getData(new WritableStream({write(chunk) {
          total += chunk.byteLength
          if (total > limit) throw new Error('Site exceeds the publication limit.')
          chunks.push(chunk)
        }}),{useWebWorkers:false, checkSignature:true})
      }
      const blob = new Blob(chunks)
      if (blob.size !== entry.uncompressedSize) throw new Error('Incomplete file in website archive.')
      files.push({path,blob})
    }
  } finally { await reader.close() }
  if (!files.some(f=>f.path === 'index.html' && f.blob.size)) throw new Error('Website has no index.html.')
  if (!paths.has('.nojekyll')) files.push({path:'.nojekyll',blob:new Blob([])})
  return files
}

function base64(bytes) {
  let s = ''
  for (let i=0;i<bytes.length;i+=0x4000) s += String.fromCharCode(...bytes.subarray(i,i+0x4000))
  return btoa(s)
}

export function connectGitHub(token) {
  if (!/^[a-zA-Z0-9_]{20,300}$/.test(token)) throw new Error('Enter a GitHub access token.')
  async function api(path, method='GET', body, allow=[]) {
    let r
    try {
      r = await fetch(github + path, {method,credentials:'omit',cache:'no-store',redirect:'error',
        signal:AbortSignal.timeout(45000),
        headers:{Accept:'application/vnd.github+json', Authorization:'Bearer ' + token,
          ...(body ? {'Content-Type':'application/json'} : {})},
        body:body ? JSON.stringify(body) : undefined})
    } catch { throw new Error('GitHub did not respond. Check your connection and try again.') }
    if (allow.includes(r.status)) return null
    if (r.status === 401) throw new Error('GitHub rejected the token. Connect with a valid token.')
    if (r.status === 429 || r.headers.get('x-ratelimit-remaining') === '0') throw new Error('GitHub’s request limit was reached. Try again later.')
    if (r.status === 403) throw new Error('GitHub denied access. Check repository access and write permissions for Contents, Pages and Administration.')
    if (r.status === 404) throw new Error('GitHub could not find this repository or the token cannot access it.')
    if (r.status === 409 || r.status === 422) throw new Error('GitHub rejected this change. Check the repository name, branch rules and Pages settings before retrying.')
    if (!r.ok) throw new Error('GitHub returned an error ('+r.status+'). Check your repository before trying again.')
    return r.status === 204 ? {} : r.json()
  }
  async function user() {
    const {id,login} = await api('/user')
    if (!login || !Number.isSafeInteger(id)) throw new Error('Could not confirm your GitHub identity.')
    return {login,id}
  }
  async function repositories(page=1) {
    const list = await api('/user/repos?per_page=100&sort=pushed&page='+page)
    return {more:list.length===100, items:list.filter(r=>!r.private && !r.archived && !r.disabled && r.permissions?.push!==false).map(r=>r.full_name)}
  }
  async function inspect(t) {
    const path = '/repos/'+t.repository
    const repo = await api(path)
    if (repo.full_name.toLowerCase()!==t.repository.toLowerCase() || repo.private || repo.archived ||
        repo.disabled || repo.visibility!=='public' || repo.permissions?.push===false) {
      throw new Error('Choose a public, writable repository. Private and archived repositories are excluded.')
    }
    const pages = await api(path+'/pages','GET',null,[404])
    if ((!pages && repo.has_pages) || (pages && (pages.source?.branch!==t.branch ||
        pages.source?.path!=='/' || pages.build_type==='workflow' || pages.cname))) {
      throw new Error('This repository has another Pages configuration. Choose a separate repository to keep that site intact.')
    }
    const ref = await api(path+'/git/ref/heads/'+t.branch,'GET',null,[404,409])
    let head=null,tree=null
    if (ref) {
      head=ref.object.sha
      const commit = await api(path+'/git/commits/'+head)
      tree = commit.tree.sha
      if (commit.message.trim()!==marker(tree)) {
        throw new Error('This branch contains other work or manual edits. Choose a new branch or a dedicated repository.')
      }
    } else if (pages) {
      throw new Error('The active Pages branch could not be verified. No changes were made.')
    }
    return {path,head,tree,pages,repoId:repo.id,empty:!ref && repo.size===0,defaultBranch:repo.default_branch}
  }
  async function upload(site, state) {
    const entries = []
    const decoder = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true})
    for (const {path,blob} of site) {
      const entry = {path,mode:'100644',type:'blob'}
      const bytes = new Uint8Array(await blob.arrayBuffer())
      try { entry.content = decoder.decode(bytes) }
      catch {
        const file = await api(state.path+'/git/blobs','POST',{encoding:'base64',content:base64(bytes)})
        entry.sha = file.sha
      }
      entries.push(entry)
    }
    return (await api(state.path+'/git/trees','POST',{tree:entries})).sha
  }
  async function publish(plan, files, progress, pushed) {
    const {destination:t,account,create} = plan
    const who = await user()
    if (who.id!==account.id || who.login!==account.login) throw new Error('GitHub account changed. Connect again.')
    if (create) {
      if (t.owner!==who.login) throw new Error('Create repositories only in your own GitHub account.')
      progress('Creating your public repository…')
      const repo = await api('/user/repos','POST',{name:t.name,private:false,auto_init:false})
      if (repo.full_name.toLowerCase()!==t.repository.toLowerCase()) throw new Error('GitHub returned a different repository. Verify the name and retry.')
      plan.repoId=repo.id
    }
    progress('Checking the repository and branch…')
    const state = await inspect(t)
    if (state.repoId!==plan.repoId || state.head!==plan.head) throw new Error('The destination changed. Review it again before publishing.')
    const author = {name:who.login,email:who.id+'+'+who.login+'@users.noreply.github.com'}
    // An empty GitHub repository needs an initial commit before the Git data API works.
    if (state.empty) {
      const any = await api(state.path+'/branches?per_page=1','GET',null,[409])
      if (!any?.length) {
        progress('Preparing the empty repository…')
        const seed = await api(state.path+'/contents/.nojekyll','PUT',
          {message:'Prepare GitHub Pages for OntoReview',content:'Cg==',author,committer:author})
        const ref = await api(state.path+'/git/ref/heads/'+t.branch,'GET',null,[404])
        if (ref && ref.object.sha!==seed.commit.sha) throw new Error('The destination changed. Check the branch before retrying.')
        state.head=ref?.object.sha || null
      }
    }
    progress('Sending website files to GitHub…')
    const tree = await upload(files,state)
    let revision=state.head
    const changed = tree!==state.tree
    if (changed) {
      progress('Committing the website to '+t.branch+'…')
      const commit = await api(state.path+'/git/commits','POST',
        {message:marker(tree),tree,parents:state.head?[state.head]:[],author,committer:author})
      revision=commit.sha
      if (state.head) await api(state.path+'/git/refs/heads/'+t.branch,'PATCH',{sha:revision,force:false})
      else await api(state.path+'/git/refs','POST',{ref:'refs/heads/'+t.branch,sha:revision})
    }
    const ref=await api(state.path+'/git/ref/heads/'+t.branch)
    if (ref.object.sha!==revision) throw new Error('The branch changed. Check the latest commit on GitHub.')
    await pushed(revision)
    if (!state.pages) {
      progress('Enabling GitHub Pages…')
      // GitHub can enable Pages automatically when gh-pages is first pushed.
      // Let status() verify the source and build revision even if creation raced.
      await api(state.path+'/pages','POST',{source:{branch:t.branch,path:'/'},build_type:'legacy'},[409])
    } else if (!changed && state.pages.status==='errored') {
      await api(state.path+'/pages/builds','POST',{})
    }
    return {revision,changed}
  }
  async function status(t, revision) {
    const path='/repos/'+t.repository+'/pages'
    const pages=await api(path,'GET',null,[404])
    if (!pages) return 'pushed'
    if (pages.source?.branch!==t.branch || pages.source?.path!=='/' || pages.cname || pages.build_type==='workflow') {
      throw new Error('Pages settings changed. Verify the destination on GitHub.')
    }
    const latest=await api(path+'/builds/latest','GET',null,[404])
    if (!latest || latest.commit!==revision) {
      const current=await api('/repos/'+t.repository+'/git/ref/heads/'+t.branch,'GET',null,[404])
      if (current?.object.sha!==revision) throw new Error('The publication branch now points to a different commit. Check the latest deployment on GitHub.')
      return 'building'
    }
    if (latest.status==='errored') return 'failed'
    return latest.status==='built' && pages.status==='built' ? 'live' : 'building'
  }
  return {user,repositories,inspect,publish,status}
}
