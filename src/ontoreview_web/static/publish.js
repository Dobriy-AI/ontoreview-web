import {connectGitHub,siteFiles,target} from './github-pages.js'

const el = id => document.getElementById(id)
const params = new URLSearchParams(location.search)
const workspace = params.get('workspace'), job = params.get('run')
const api = '/api/workspaces/'+workspace+'/jobs/'+job
let client, account, plan, files, receipt
let history = [], busy = false, create = false, page = 0, timer
const states = {pushed:'Commit saved',building:'Building',live:'Published',failed:'Build failed'}

function external(label,url,primary=false) {
  const a=document.createElement('a')
  a.href=url
  a.target='_blank'
  a.rel='noopener noreferrer'
  a.textContent=label
  if (primary) a.className='primary'
  return a
}
function show(id) {
  for (const section of ['connection','choose','confirmation','result']) el(section).hidden=id!==section
  el('account').hidden=!account
  el('error').textContent=''
  el('progress').textContent=''
}
function mode(isNew) {
  create=isNew
  el('new').setAttribute('aria-pressed',String(create))
  el('existing').setAttribute('aria-pressed',String(!create))
  el('select').hidden=create
  el('address-label').textContent=create?'New repository name under '+account.login:'GitHub address or owner/repository'
  el('address').placeholder=create?'ontology-docs':'owner/ontology-docs'
  el('address').value=''
  el('repo').value=''
}
function progress(text) { el('progress').textContent=text }
function action(fn) {
  return async () => {
    if (busy) return
    clearTimeout(timer)
    busy=true
    el('error').textContent=''
    el('warning').textContent=''
    const controls=[...document.querySelectorAll('button,input,select')].filter(n=>!n.disabled)
    for (const n of controls) n.disabled=true
    try { await fn() }
    catch (e) {
      el('error').textContent=e.message || 'An unexpected error occurred. Check the destination and try again.'
    } finally {
      progress('')
      for (const n of controls) n.disabled=false
      el('publish').disabled=!el('consent').checked
      busy=false
    }
  }
}

async function service(path='',options={}) {
  const r=await fetch(api+path,{cache:'no-store',...options})
  if (!r.ok) {
    if (r.status===401) throw new Error('Your session expired. Open OntoReview and start again.')
    if (r.status===409) throw new Error('This run has no website. Check the report for required metadata, then build again.')
    throw new Error('This website is unavailable. Check your workspace access and run history.')
  }
  return r
}

function historyList(records) {
  history=records
  el('history').hidden=!records.length
  el('receipts').replaceChildren()
  for (const record of records) {
    const t=target(record.repository,record.branch)
    const row=document.createElement('article')
    const title=document.createElement('strong')
    title.textContent=t.repository+' / '+t.branch
    const status=document.createElement('p')
    status.textContent=states[record.status]+' on '+new Date(record.updated_at).toLocaleString()
    row.append(title,status,external('Commit '+record.revision.slice(0,7),'https://github.com/'+t.repository+'/commit/'+record.revision))
    if (record.status==='live') row.append(external('Open website ↗',t.url))
    const button=document.createElement('button')
    button.className='plain'
    button.textContent='Redeploy'
    button.onclick=()=>{
      if (busy) return
      clearTimeout(timer)
      plan=null
      mode(false)
      el('address').value=t.repository
      el('branch').value=t.branch
      show(client?'choose':'connection')
      if (!client) el('warning').textContent='Connect GitHub to redeploy to '+t.repository+'.'
      el(client?'review':'token').focus()
    }
    row.append(document.createElement('br'),button)
    if (client && record.status!=='live') {
      const refresh=document.createElement('button')
      refresh.className='plain'
      refresh.textContent='Check status'
      refresh.onclick=action(async()=>{
        receipt=record
        show('result')
        result()
        await check()
      })
      row.append(refresh)
    }
    el('receipts').append(row)
  }
}

async function save(status) {
  receipt.status=status
  const {repository,branch,revision}=receipt
  try {
    const r=await service('/publications',{method:'PUT',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({repository,branch,revision,status})})
    historyList((await r.json()).history)
  } catch {
    el('warning').textContent='The GitHub commit was saved, but OntoReview could not save the receipt. Keep the GitHub link.'
  }
}

function result() {
  const t=target(receipt.repository,receipt.branch)
  const live=receipt.status==='live'
  el('outcome').textContent=states[receipt.status]
  el('outcome-detail').textContent={
    pushed:'Your files are on GitHub. If Pages is still off, check your token permissions and try publishing again.',
    building:'GitHub is building this revision. The link opens once GitHub confirms the published commit.',
    failed:'GitHub could not build the site. Review the build log on GitHub, then try again.',
    live:'GitHub confirmed this revision is live. Share the website link below.'
  }[receipt.status]
  el('links').replaceChildren()
  if (live) el('links').append(external(t.url,t.url,true))
  el('links').append(external('View commit '+receipt.revision.slice(0,7)+' ↗','https://github.com/'+t.repository+'/commit/'+receipt.revision))
  if (!live) el('links').append(external('View GitHub builds ↗','https://github.com/'+t.repository+'/actions'))
  el('check').hidden=live
}
async function check(attempt=0) {
  progress('Checking the GitHub Pages build…')
  const state=await client.status(receipt,receipt.revision)
  if (state!==receipt.status) await save(state)
  result()
  if (['pushed','building'].includes(state) && attempt<20) {
    timer=setTimeout(action(()=>check(attempt+1)),attempt<4?5000:12000)
  }
}
async function list() {
  const {items,more}=await client.repositories(page+1)
  page++
  for (const repo of items) el('repo').add(new Option(repo,repo))
  el('more').hidden=!more
}
el('connect').onclick=action(async()=>{
  progress('Connecting directly to GitHub…')
  const token=el('token').value.trim()
  el('token').value=''
  const session=connectGitHub(token)
  account=await session.user()
  client=session
  el('identity').textContent='Connected as '+account.login
  show('choose')
  historyList(history)
  try { await list() }
  catch { el('warning').textContent='Repository list unavailable. Enter the repository address directly.' }
})
el('token').onkeydown=event=>{ if (event.key==='Enter') el('connect').click() }
el('disconnect').onclick=()=>location.reload()
el('more').onclick=action(list)
el('new').onclick=()=>mode(true)
el('existing').onclick=()=>mode(false)
el('repo').onchange=()=>{el('address').value=el('repo').value}
el('address').oninput=()=>{el('repo').value=''}
el('review').onclick=action(async()=>{
  const address=el('address').value.trim()
  const t=target(create?account.login+'/'+address:address,el('branch').value.trim())
  progress('Checking your destination…')
  const state=create?{head:null}:await client.inspect(t)
  plan={destination:t,account,create,repoId:state.repoId,head:state.head}
  el('target').textContent=t.repository
  el('ref').textContent=t.branch
  el('url').textContent=t.url
  el('changes').textContent=(create?'Create a new public repository. ':state.head?'Update the previously published site. ':'Create a new publication branch. ')+
    (state.empty||create?'An empty repository will first receive a .nojekyll file on its default branch. ':'')+
    (state.pages?'':'Enable GitHub Pages for this branch. ')
  el('consent').checked=false
  el('publish').textContent=state.head?'Redeploy to GitHub Pages':'Publish to GitHub Pages'
  show('confirmation')
})
el('consent').onchange=()=>{el('publish').disabled=!el('consent').checked}
el('edit').onclick=()=>show('choose')
el('again').onclick=()=>{
  clearTimeout(timer)
  mode(false)
  el('address').value=receipt.repository
  el('branch').value=receipt.branch
  show('choose')
}
el('publish').onclick=action(async()=>{
  if (!el('consent').checked || !plan) return
  const approved=plan
  plan=null
  el('consent').checked=false
  receipt=null
  try {
    await (await service('/publications')).json()
    await client.publish(approved,files,progress,async revision=>{
      const {repository,branch}=approved.destination
      receipt={repository,branch,revision}
      await save('pushed')
      show('result')
      result()
    })
    await check()
  } catch (e) {
    if (!receipt) {
      mode(false)
      el('address').value=approved.destination.repository
      show('choose')
    }
    throw e
  }
})
el('check').onclick=action(()=>check())
window.addEventListener('pagehide',()=>{
  clearTimeout(timer)
  el('token').value=''
  client=null
})
window.addEventListener('pageshow',event=>{if(event.persisted) location.reload()})
async function init() {
  if (![job,workspace].every(v=>v && /^[a-f0-9-]{36}$/.test(v))) throw new Error('Open a website from Run history to publish it.')
  const [data,run]=await Promise.all([service('/publications').then(r=>r.json()),service().then(r=>r.json())])
  const file='/artifacts/'+data.artifact
  files=await siteFiles(await (await service(file)).blob())
  el('download').href=api+file
  el('filename').textContent=run.original_name
  el('info').textContent=files.length+' files, '+files.filter(f=>f.path.endsWith('.html')).length+' HTML pages'
  for (const f of files) {
    const li=document.createElement('li')
    li.textContent=f.path
    el('files').append(li)
  }
  el('source').hidden=el('setup').hidden=false
  historyList(data.history)
  if (history.length) {
    el('address').value=history[0].repository
    el('branch').value=history[0].branch
  }
}
init().catch(e=>{el('error').textContent=e.message}).finally(()=>{el('loading').hidden=true})
