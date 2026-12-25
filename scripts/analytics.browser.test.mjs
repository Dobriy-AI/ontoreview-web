// Real Matomo SDK with intercepted collection, isolated app fixtures and local HTML.
// Run after starting the local app. No production analytics or accounts are written.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {readFile, writeFile, mkdir} from 'node:fs/promises'
const require = createRequire(import.meta.url)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const LOCAL = process.env.BASE_URL || 'http://127.0.0.1:4202'
const OUT = process.env.QA_OUTPUT || 'artifacts/analytics'
await mkdir(OUT, {recursive: true})
const KEY = 'ontoreview.analytics.v1'
const PRIVATE = 'PRIVATE-content-7c09'
const workspace = '86d66f0b-9ba7-4af6-bcd8-abc3c4259ad2'
const jobId = 'c45432bf-8cc4-429c-8dd1-d6de8eeed753'
const accepted = () => ({version:'2026-12-04.1',analytics:true,updatedAt:Date.now(),expiresAt:Date.now()+86400000})
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const wait = async (fn, label) => { for(let n=0;n<80;n++){if(fn())return;await sleep(100)} assert.ok(fn(),label) }
for (const browserType of [chromium, webkit].filter(b => !process.env.TEST_BROWSER || b.name() === process.env.TEST_BROWSER)) {
  const browser = await browserType.launch({headless:true})
  async function setup({width=1440, webdriver=false, stored=null, broken=false, blockedStorage=false, dnt=false}={}) {
    const context = await browser.newContext({viewport:{width,height:960},reducedMotion:'reduce'})
    const requests=[], errors=[]
    let run=null, state='queued'
    // WebKit's protocol omits Beacon bodies. Observe the Blob, then use the real transport.
    if(browserType.name()==='webkit') {
      await context.exposeBinding('captureAnalytics',(_,body)=>requests.push(new URLSearchParams(body)))
      await context.addInitScript(()=>{
        const original=navigator.sendBeacon.bind(navigator)
        navigator.sendBeacon=(url,data)=>{
          if(String(url).startsWith('https://matomo.dobriy.ai/')) Promise.resolve(typeof data==='string'?data:data.text()).then(window.captureAnalytics)
          return original(url,data)
        }
      })
    }
    await context.addInitScript(({webdriver,stored,blockedStorage,dnt,KEY})=>{
      Object.defineProperty(navigator,'webdriver',{get:()=>webdriver})
      if(dnt){Object.defineProperty(navigator,'doNotTrack',{get:()=>'1'});Object.defineProperty(navigator,'globalPrivacyControl',{get:()=>true})}
      if(stored) localStorage.setItem(KEY,JSON.stringify(stored))
      if(blockedStorage){Storage.prototype.getItem=()=>{throw new Error('Storage disabled')};Storage.prototype.setItem=()=>{throw new Error('Storage disabled')}}
    },{webdriver,stored,blockedStorage,dnt,KEY})
    await context.route('**/*',async route=>{
      const request=route.request(),url=new URL(request.url())
      if(url.hostname==='matomo.dobriy.ai') {
        if(request.method()!=='OPTIONS'&&(request.postData()||url.search)) requests.push(new URLSearchParams(request.postData() || url.search))
        return route.fulfill({status:204,headers:{'access-control-allow-origin':'*'}})
      }
      if(!['ontoreview.net','ontoreview.org'].includes(url.hostname)) return route.fulfill({status:200,body:'',contentType:'text/javascript'})
      if(broken&&url.pathname==='/assets/matomo.js') return route.abort()
      const json = body=>route.fulfill({json:body})
      if(url.pathname==='/api/me') return json({user:{name:PRIVATE,email:PRIVATE+'@example.invalid',is_guest:true},expires_at:new Date(Date.now()+86400000).toISOString(),workspaces:[{id:workspace,name:PRIVATE,kind:'guest'}],organisations_configured:false})
      if(url.pathname==='/api/build-options') return json({rules:{}})
      if(url.pathname==='/api/config') return json({environment:'test',login_configured:true,guest_seconds:86400,max_upload_bytes:10485760})
      if(url.pathname.endsWith('/jobs')&&request.method()==='POST') {
        run={id:jobId,profile:'rules',state:'queued',original_name:PRIVATE+'.ttl',created_at:new Date().toISOString(),source_sha256:'a'.repeat(64)}
        return json(run)
      }
      if(url.pathname.endsWith('/jobs')&&request.method()==='GET') return json({jobs:run?[{...run,state,summary:state==='completed'?{raw_findings:7}:null}]:[]})
      if(url.pathname.endsWith('/result')&&!url.pathname.includes('/download/')) return route.fulfill({body:await readFile(new URL('../src/ontoreview_web/landing/assets/example-assessment.json',import.meta.url)),contentType:'application/json'})
      if(url.pathname.includes('/download/')) return route.fulfill({status:200,body:'{}',headers:{'content-type':'application/json','content-disposition':'attachment; filename=result.json'}})
      const path=url.pathname==='/app'?'/assets/index.html':url.pathname
      const response=await context.request.get(LOCAL+path+url.search)
      return route.fulfill({status:response.status(),body:await response.body(),headers:response.headers()})
    })
    const page=await context.newPage()
    await page.clock.install()
    page.on('pageerror',error=>errors.push(error.message))
    return {context,page,requests,errors,complete(){state='completed'}}
  }
  const qa=await setup()
  const {page,context,requests,errors}=qa
  await page.goto('https://ontoreview.net/?secret='+PRIVATE+'&utm_source=linkedin&utm_campaign=ontoreview-launch',{waitUntil:'domcontentloaded'})
  await page.waitForSelector('[data-choice="accept"]')
  assert.equal(requests.length,0,'no requests before consent')
  assert.equal(await page.locator('script[src="/assets/matomo.js"]').count(),0,'SDK not loaded before consent')
  await page.screenshot({path:OUT+'/'+browserType.name()+'-privacy-desktop.png'})
  await page.locator('[data-choice="accept"]').click()
  try { await wait(()=>requests.some(p=>p.get('action_name')==='OntoReview /'),'initial pageview') } catch(error) { console.log('initial diagnostics',errors,requests.map(p=>p.toString()),await page.evaluate(()=>({enabled:window.OntoReviewAnalytics?.isEnabled(),sdk:!!window.Matomo,choice:localStorage.getItem('ontoreview.analytics.v1'),webdriver:navigator.webdriver}))); throw error }
  assert.equal(requests.filter(p=>p.get('action_name')==='OntoReview /'&&!p.has('e_c')).length,1)
  assert.ok(requests.some(p=>p.get('dimension2')==='linkedin:ontoreview-launch'))
  assert.ok((await context.cookies()).some(c=>c.name.startsWith('_pk_id')),'consented first-party cookie')
  await wait(()=>requests.some(p=>p.get('e_c')==='Visibility'),'visible CTA reporting')
  await page.locator('.hero-video-play').click()
  await wait(()=>requests.some(p=>p.get('e_a')==='video-open'),'video open')
  await page.locator('.hero-video-fit').click()
  await page.keyboard.press('Escape')
  await page.locator('[data-filter="warning"]').click()
  await page.locator('[data-feature="documentation"]').click()
  await page.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight))
  await wait(()=>requests.some(p=>p.get('e_a')==='scroll-depth'),'scroll milestones')
  await page.keyboard.press('Shift')
  await page.clock.runFor(17000)
  await wait(()=>requests.some(p=>p.get('e_a')==='active-seconds'),'active engagement')
  await page.clock.resume()
  const second=await context.newPage()
  await second.goto('https://ontoreview.net/about',{waitUntil:'domcontentloaded'})
  await wait(()=>requests.some(p=>p.get('action_name')==='OntoReview /about'),'second tab pageview')
  await page.evaluate(()=>window.OntoReviewAnalytics.choose(false))
  await second.waitForFunction(()=>!window.OntoReviewAnalytics.isEnabled())
  await sleep(600)
  const stopped=requests.length
  await second.locator('[data-featurehub-trigger]').click()
  await page.evaluate(()=>window.OntoReviewAnalytics.track('video-open','walkthrough'))
  await sleep(600)
  assert.equal(requests.length,stopped,'withdrawal stops both tabs')
  assert.ok(!(await context.cookies()).some(c=>c.name.startsWith('_pk_')),'withdrawal clears cookies')
  await second.close()
  await page.goto('https://ontoreview.net/app?token='+PRIVATE+'#issues/'+jobId,{waitUntil:'domcontentloaded'})
  await page.evaluate(()=>window.OntoReviewAnalytics.choose(true))
  await wait(()=>requests.some(p=>p.get('url')==='https://ontoreview.net/app/issues'&&!p.has('e_c')),'sanitised SPA view')
  await wait(()=>requests.some(p=>p.get('e_a')==='workspace-ready'),'workspace readiness after consent')
  let views=requests.filter(p=>p.get('url')==='https://ontoreview.net/app/issues'&&!p.has('e_c')).length
  await page.evaluate(()=>location.hash='issues/second-private-report')
  await sleep(600)
  assert.equal(requests.filter(p=>p.get('url')==='https://ontoreview.net/app/issues'&&!p.has('e_c')).length,views,'job IDs do not create extra view categories')
  await page.locator('#nav-build').click()
  await page.locator('#ontology').setInputFiles({name:PRIVATE+'.ttl',mimeType:'text/turtle',buffer:Buffer.from('@prefix ex: <http://example.org/> . ex:a ex:b ex:c .')})
  await page.locator('#upload-button').click()
  await wait(()=>requests.some(p=>p.get('e_a')==='assessment-queued'),'server accepted assessment')
  assert.match(await page.locator('#feedback').textContent(), /Assessment queued/)
  qa.complete()
  await page.locator('#nav-history').click()
  await page.locator('#refresh').click()
  await wait(()=>requests.some(p=>p.get('e_a')==='assessment-completed'),'observed completion')
  assert.equal(await page.locator('#feedback').textContent(), '', 'completed assessments clear the queue notice')
  await page.locator('#refresh').click()
  await sleep(700)
  assert.equal(requests.filter(p=>p.get('e_a')==='assessment-completed').length,1,'no duplicate completion from polling')
  // Keep the fixture document alive so WebKit's asynchronous Beacon observer can read it.
  await page.locator('a').filter({hasText:'JSON result'}).evaluate(a=>a.addEventListener('click',e=>e.preventDefault()))
  await page.locator('a').filter({hasText:'JSON result'}).click()
  try { await wait(()=>requests.some(p=>p.get('download')==='https://ontoreview.net/download/result'),'generic download') } catch(error) { console.log('download diagnostics',errors,requests.slice(-12).map(p=>p.toString()),page.url()); throw error }
  await page.evaluate(()=>{
    const a=document.createElement('a');a.textContent='External term';a.href='https://private-ontology.example/secret.pdf';a.id='private-term';a.target='_blank';document.body.append(a)
  })
  await page.locator('#private-term').click()
  await page.evaluate(()=>window.OntoReviewAnalytics.track('form-error','validation'))
  await wait(()=>requests.some(p=>p.get('e_a')==='form-error'),'bounded validation event')
  const serialized=requests.map(p=>p.toString()).join('\n')
  for(const secret of [PRIVATE,workspace,jobId,'second-private-report','private-ontology','secret=','token=']) assert.ok(!decodeURIComponent(serialized).includes(secret),'private data excluded: '+secret)
  assert.ok(requests.every(p=>p.get('idsite')==='33'),'dedicated property')
  assert.ok(requests.every(p=>!p.has('uid')&&!p.has('search')),'no user IDs or search terms')
  assert.deepEqual(errors,[],'no page errors')
  await writeFile(OUT+'/'+browserType.name()+'-requests.json',JSON.stringify(requests.map(p=>p.toString()),null,2))
  await context.close()
  for(const options of [{webdriver:true},{stored:{...accepted(),expiresAt:Date.now()-1}},{stored:{...accepted(),version:'old'}},{broken:true},{blockedStorage:true},{dnt:true}]) {
    const t=await setup(options)
    await t.page.goto('https://ontoreview.org/',{waitUntil:'domcontentloaded'})
    assert.equal(t.requests.length,0,'no automatic acceptance of expired or invalid choices')
    await t.page.locator('[data-choice="accept"]').click()
    if(options.webdriver||options.broken) {await sleep(500);assert.equal(t.requests.length,0)}
    else await wait(()=>t.requests.some(p=>p.get('action_name')==='OntoReview /'),'acceptance works on alias')
    await t.page.locator('.hero-video-play').click()
    assert.equal(await t.page.locator('#hero-media iframe').count(),1,'product works if tracking is unavailable')
    assert.deepEqual(t.errors,[])
    await t.context.close()
  }
  const mobile=await setup({width:320})
  await mobile.page.goto('https://ontoreview.org/auth',{waitUntil:'domcontentloaded'})
  const box=await mobile.page.locator('.analytics-panel').boundingBox()
  assert.ok(box.x>=0&&box.x+box.width<=320)
  await mobile.page.screenshot({path:OUT+'/'+browserType.name()+'-privacy-mobile.png'})
  await mobile.page.locator('[data-choice="reject"]').click()
  await mobile.page.locator('[data-analytics-settings]').click()
  assert.ok(await mobile.page.locator('.analytics-panel').isVisible())
  await mobile.page.keyboard.press('Escape')
  assert.ok(await mobile.page.locator('.analytics-panel').isHidden())
  await mobile.page.goto('https://ontoreview.org/?analytics_test=1',{waitUntil:'domcontentloaded'})
  await mobile.page.evaluate(()=>window.OntoReviewAnalytics.choose(true))
  await sleep(400)
  assert.equal(mobile.requests.length,0,'staff traffic excluded')
  await mobile.context.close()
  // Matomo defers events during its first 800ms. Revoking consent must also
  // cancel those sends, including XHR and image fallback when Beacon is absent.
  for (const transport of ['beacon', 'xhr', 'image']) {
    const pending = await setup({stored:accepted()})
    const requestUrl = 'https://matomo.dobriy.ai/matomo.php'
    if (transport !== 'beacon') await pending.context.addInitScript(() => { navigator.sendBeacon = undefined })
    await pending.page.goto('https://ontoreview.net/about',{waitUntil:'domcontentloaded'})
    await wait(()=>pending.requests.some(p=>p.get('action_name')==='OntoReview /about'),'queued consent fixture ready')
    await pending.page.evaluate(({transport,requestUrl}) => {
      const tracker = window.Matomo.getTracker(requestUrl, '33')
      tracker.requireConsent()
      tracker.setConsentGiven()
      tracker.disableBrowserFeatureDetection()
      tracker.setRequestMethod(transport === 'image' ? 'GET' : 'POST')
      tracker.trackPageView('consented transport fixture')
      tracker.trackEvent('Video','video-open','queued-withdrawal-regression')
      tracker.forgetConsentGiven()
      window.OntoReviewAnalytics.choose(false)
    },{transport,requestUrl})
    await pending.page.clock.runFor(2500)
    await sleep(250)
    assert.ok(!pending.requests.some(p=>p.get('e_n')==='queued-withdrawal-regression'), transport+' drops events queued before withdrawal')
    await pending.context.close()
  }
  console.log('PASS',browserType.name(),'consent, withdrawal, queued transport cancellation, tabs, expiry, DNT/GPC, redaction, SPA, outcomes, SDK failure, storage failure, alias, mobile')
  await browser.close()
}
