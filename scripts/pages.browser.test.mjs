// Real loopback app and engine, with GitHub intercepted before any external request.
import {createRequire} from 'node:module'
import {readFile} from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const browsers = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4208'
const token='only_a_simulated_value_12345'
const ttl=await readFile(new URL('../tests/fixtures/night-sky.ttl',import.meta.url))
const output=process.env.QA_OUTPUT
for(const engine of ['chromium','webkit']) {
  const guest=engine==='webkit'
  const browser=await browsers[engine].launch()
  const ctx=await browser.newContext({viewport:{width:guest?390:1376,height:guest?844:930},reducedMotion:'reduce'})
  const page=await ctx.newPage()
  let pub
  const shot=async(p,id)=>{
    await p.evaluate(()=>document.fonts.ready)
    assert(await p.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1))
    if(output) await p.screenshot({path:output+'/pages-'+engine+'-'+id+'.png',fullPage:true})
  }
  ctx.setDefaultTimeout(7500)
  const errors=[],writes=[]
  const sha='b'.repeat(40),tree='c'.repeat(40)
  const repository='sample-reader/night-sky'
  let commit,ref,pages,manual=false,other=false,built=false,initial=guest
  let created=false,denied=false,update=false
  ctx.on('page',p=>p.on('pageerror',e=>errors.push(e.message)))
  await ctx.route('**/*',async route=>{
    const req=route.request(), url=new URL(req.url()), method=req.method()
    if(url.origin===origin){
      if(JSON.stringify(req.headers()).includes(token) || req.postData()?.includes(token)) errors.push('token sent to app')
      return route.continue()
    }
    if(url.origin!=='https://api.github.com') return route.abort()
    const headers={'access-control-allow-origin':'*','access-control-allow-methods':'GET,POST,PUT,PATCH','access-control-allow-headers':'content-type,authorization'}
    const reply=(json,status=200)=>route.fulfill({status,headers,json})
    if(method==='OPTIONS')return route.fulfill({status:204,headers})
    if(req.headers().authorization!=='Bearer '+token) return reply({},401)
    const endpoint=url.pathname.replace('/repos/'+repository,'')
    if(method!=='GET')writes.push(endpoint)
    if(endpoint==='/user') return reply({login:'sample-reader',id:9876})
    if(endpoint==='/user/repos' && method==='GET') return reply([{full_name:repository,permissions:{push:true}},{full_name:'other/private',private:true}])
    const body=req.postDataJSON()
    if(endpoint==='/user/repos' && method==='POST'){
      assert.equal(body.private,false)
      created=true
      return reply({full_name:repository,id:27},201)
    }
    if(endpoint==='') return reply({id:27,visibility:'public',full_name:repository,permissions:{push:true},has_pages:!!pages,size:initial?0:100})
    if(endpoint==='/branches') return reply([])
    if(endpoint==='/contents/.nojekyll'){initial=false;return reply({commit:{sha:'a'.repeat(40)}},201)}
    if(endpoint==='/git/ref/heads/gh-pages')return ref?reply({object:{sha:ref}}):reply({},404)
    if(endpoint==='/git/trees'){
      assert(body.tree.find(f=>f.path==='index.html').content.includes('Night Sky Atlas'))
      assert(body.tree.find(f=>f.path==='de/classes.html').content.includes('Teleskop'))
      assert(!body.tree.some(f=>f.path.includes('.github') || f.path==='.ontoreview-build'))
      return reply({sha:update?'e'.repeat(40):tree},201)
    }
    if(endpoint==='/git/commits'){
      commit={tree:{sha:body.tree},message:body.message}
      if(update)assert.deepEqual(body.parents,[sha])
      assert.equal(body.author.name,'sample-reader')
      return reply({sha:update?'f'.repeat(40):sha},201)
    }
    if(endpoint==='/git/commits/'+ref)return reply(manual?{...commit,message:'Manual work'}:commit)
    if(endpoint==='/git/refs/heads/gh-pages'){
      assert.equal(method,'PATCH')
      assert.equal(body.force,false)
      ref=body.sha
      return reply({},200)
    }
    if(endpoint==='/git/refs'){assert.equal(body.ref,'refs/heads/gh-pages');ref=sha;return reply({},201)}
    if(endpoint==='/pages' && method==='POST'){
      if(denied)return reply({},403)
      pages=body
      assert.equal(body.source.branch,'gh-pages')
      // Newly created gh-pages branches can enable Pages before our POST.
      return guest ? reply({message:'Pages site already exists'},409) : reply(pages,201)
    }
    if(endpoint==='/pages')return other?reply({source:{branch:'other'}}):pages?reply({...pages,status:built?'built':'building'}):reply({},404)
    if(endpoint==='/pages/builds/latest')return reply({status:'built',commit:built?ref:'d'.repeat(40)})
    errors.push(method+' '+endpoint)
    return reply({},400)
  })
  try {
    if(!guest) await ctx.addCookies([{url:origin,name:'ontoweb_session',value:process.env.LOCAL_TEST_SESSION}])
    else await ctx.request.post(origin+'/auth/guest',{headers:{Origin:origin}})
    await page.goto(origin+'/app')
    const reject=page.locator('[data-choice="reject"]').first()
    if(await reject.isVisible())await reject.click()
    const form=page.locator('#upload-form')
    await form.locator('input[value="site"]').check()
    await form.locator('[name=reasoner]').selectOption('off')
    for(const n of ['robot','ontocheck','iri_checks'])await form.locator('[name="'+n+'"]').uncheck()
    await form.locator('summary').filter({hasText:'Documentation'}).click()
    await form.locator('[name="layout"]').selectOption('multi')
    await form.locator('[name="additional_languages"]').fill('de')
    await form.locator('#ontology').setInputFiles({name:'night-sky.ttl',mimeType:'text/turtle',buffer:ttl})
    await page.locator('#build-submit').click()
    const link=page.locator('#review-view a[href^="/publish"]').first()
    await link.waitFor({timeout:45000})
    await shot(page,'results')
    const opened=ctx.waitForEvent('page')
    await link.click()
    pub=await opened
    await pub.locator('#token').waitFor()
    await shot(pub,'connect')
    const auth=async()=>{
      await pub.fill('#token',token)
      await pub.click('#connect')
      await pub.locator('#repo').waitFor()
      assert.equal(await pub.inputValue('#token'),'')
    }
    await auth()
    await pub.waitForFunction(()=>document.querySelector('#repo').options.length===2)
    if(guest){
      await pub.click('#new')
      await pub.fill('#address','night-sky')
    }else{
      await pub.selectOption('#repo',repository)
      other=true
      await pub.click('#review')
      await pub.getByText(/another Pages configuration/).waitFor()
      other=false
    }
    await shot(pub,'select')
    await pub.click('#review')
    await pub.locator('#confirmation').waitFor()
    assert(await pub.locator('#publish').isDisabled())
    assert.equal(writes.length,0)
    await pub.check('#consent')
    await shot(pub,'confirm')
    denied=!guest
    await pub.click('#publish')
    if(denied) {
      await pub.getByText(/GitHub denied access/).waitFor()
      denied=false
      await pub.click('#again')
      await pub.click('#review')
      await pub.check('#consent')
      await pub.click('#publish')
    }
    await pub.getByText('Building',{exact:true}).waitFor()
    assert.equal(await pub.locator('#links a.primary').count(),0)
    assert.equal(created,guest)
    if(guest) {
      // A conflict alone must never validate a different publishing source.
      other=true
      await pub.click('#check')
      await pub.getByText(/Pages settings changed/).waitFor()
      assert.equal(await pub.locator('#links a.primary').count(),0)
      other=false
    }
    built=true
    await pub.click('#check')
    await pub.getByText('Published',{exact:true}).waitFor()
    await pub.locator('#receipts a').filter({hasText:'Open website'}).waitFor()
    assert.equal(await pub.locator('#links a.primary').getAttribute('href'),'https://sample-reader.github.io/night-sky/')
    await shot(pub,'published')
    await pub.reload()
    await pub.locator('#receipts button').first().click()
    await auth()
    manual=true
    await pub.click('#review')
    await pub.getByText(/manual edits/).waitFor()
    manual=false
    await pub.click('#review')
    await pub.check('#consent')
    await pub.click('#publish')
    await pub.getByText('Published',{exact:true}).waitFor()
    assert.equal(writes.filter(p=>p==='/git/commits').length,1)
    assert.equal(await pub.locator('#receipts article').count(),1)
    update=true
    await pub.click('#again')
    await pub.click('#review')
    await pub.check('#consent')
    await pub.click('#publish')
    await pub.locator('#receipts article').nth(1).waitFor()
    await pub.getByText('Published',{exact:true}).waitFor()
    assert.equal(writes.filter(p=>p==='/git/commits').length,2)
    assert.equal(ref,'f'.repeat(40))
    assert(!await pub.evaluate(t=>JSON.stringify([localStorage,sessionStorage]).includes(t),token))
    await page.goto(origin+'/app#history')
    await page.locator('#jobs a[href^="/publish"]').first().waitFor()
    await page.getByText('Redeploy',{exact:true}).first().waitFor()
    assert.deepEqual(errors,[])
    console.log(engine,guest?'guest':'signed-in','passed private build, consent, repository, branch, status, history and redeploy',writes)
  } catch(e) {
    await (pub||page).screenshot({path:(output||'.')+'/pages-debug.png',fullPage:true})
    if(pub)console.error('UI:',await pub.locator('#error').textContent().catch(()=>''),errors)
    throw e
  } finally {await browser.close()}
}
