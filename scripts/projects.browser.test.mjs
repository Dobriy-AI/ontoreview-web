// Run against a disposable loopback account with a real, local worker.
import {createRequire} from 'node:module'
import {execFileSync} from 'node:child_process'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const engine = process.env.TEST_ENGINE || 'chromium'
const browser = await require(process.env.PLAYWRIGHT_MODULE || 'playwright')[engine].launch()
const origin = 'http://127.0.0.1:4203'
const fixture = execFileSync('python3',['-c',[
  'from io import BytesIO',
  'from zipfile import ZipFile, ZIP_DEFLATED',
  'import sys',
  'b = BytesIO()',
  'with ZipFile(b,"w",compression=ZIP_DEFLATED) as z:',
  ' for src, name in [("root.ttl","books/root.ttl"),("media.ttl","media.ttl"),("questions.yaml","checks.yaml")]:',
  '  z.write("tests/fixtures/project-"+src,name)',
  ' z.writestr("unrelated.ttl","This must stay in the browser")',
  'sys.stdout.buffer.write(b.getvalue())',
].join('\n')])
const page = await browser.newPage({viewport:engine === 'webkit' ? {width:390,height:844} : {width:1280,height:940}})
page.setDefaultTimeout(12000)
const errors = []
page.on('pageerror', e => errors.push(e.message))
const capture = async (target,name) => {
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
  if (process.env.QA_OUTPUT) await target.screenshot({path:process.env.QA_OUTPUT+'/'+engine+'-project-'+name+'.png'})
}
try {
  await page.context().addCookies([{url:origin,name:'ontoweb_session',value:process.env.LOCAL_TEST_SESSION}])
  await page.route('**/*',route => route.request().url().startsWith(origin + '/') ? route.continue() : route.abort())
  await page.addInitScript(() => {
    const send = window.fetch
    window.fetch = async (url,options) => {
      if (String(url).includes('/jobs?filename=')) window.sentManifest = (await options.body.text()).split('\n')[0]
      return send(url,options)
    }
  })
  await page.goto(origin+'/app')
  await page.locator('[data-choice="reject"]').first().click()
  const form = page.locator('#upload-form')
  await form.locator('[name="reasoner"]').selectOption('off')
  for (const name of ['robot','ontocheck','iri_checks']) await form.locator('[name="'+name+'"]').uncheck()
  await page.locator('#ontology').setInputFiles({name:'library.zip',mimeType:'application/zip',buffer:fixture})
  assert.equal(await page.locator('#project-mode').isChecked(),false)
  await page.locator('#project-mode').check()
  await page.locator('#archive-file').selectOption({label:'books/root.ttl'})
  await page.locator('#project-members').getByText('media.ttl').click()
  await page.locator('#project-cq').selectOption({label:'checks.yaml'})
  await page.locator('#project-collection').check()
  assert.match(await page.locator('#project-total').innerText(),/3 of 20/)
  await form.locator('input[value="site"]').check()
  await form.locator('summary').filter({hasText:'Documentation'}).click()
  await form.locator('[name="require_metadata"]').uncheck()
  await form.locator('[name="additional_languages"]').fill('de')
  await capture(page.locator('#file-source'),'manifest')
  const upload = page.waitForRequest(r => r.method()==='POST' && r.url().includes('/jobs?filename='))
  await page.locator('#build-submit').click()
  const request = await upload
  const sent = await page.evaluate(()=>JSON.parse(window.sentManifest))
  assert.deepEqual(sent.files.map(file=>file.path),['books/root.ttl','media.ttl','checks.yaml'])
  assert.equal(request.headers()['x-ontoreview-project'],'1')
  const summary = page.locator('.project-summary')
  await summary.waitFor({timeout:45000})
  await summary.getByText('Project files (3)').click()
  await summary.getByText('Collection websites (2)').click()
  await summary.locator('summary').filter({hasText:'Which classes'}).click()
  assert.match(await summary.innerText(),/2 of 2 passed/)
  assert.match(await summary.innerText(),/Creative work/)
  await capture(summary,'report')
  assert.ok(await summary.locator('.table-scroll').evaluateAll(tables=>tables.every(el=>el.scrollWidth <= el.clientWidth + 1)))
  const site = page.getByText('site.zip',{exact:true})
  const response = await page.request.get(new URL(await site.getAttribute('href'),origin).href)
  assert.ok(response.ok())
  for (const entry of ['books/root/de/index.html','media/index.html','index.html']) assert.ok((await response.body()).includes(entry))
  await page.reload()
  await summary.waitFor()
  await page.locator('.fix-review').evaluate(el=>el.open=true)
  const title = page.locator('.fix-row').filter({hasText:'Add a title'}).first()
  await title.locator('summary').click()
  await title.locator('input:not([type=checkbox])').fill('Revised library')
  await page.getByRole('button',{name:'Save revised copy and build docs'}).click()
  const check = page.getByRole('button',{name:'Check revised copy'})
  await check.waitFor({timeout:45000})
  const next = page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('filename=ontology-v1.zip'))
  await check.click()
  const reply = await next
  assert.equal(reply.status(),201)
  const followup = await reply.json()
  await page.waitForURL('**/app#issues/'+followup.id)
  await page.getByRole('heading',{name:'Revised library',exact:true}).waitFor({timeout:45000})
  assert.match(await summary.innerText(),/2 of 2 passed/)
  assert.deepEqual(errors,[])
  console.log(engine,'passed selection, manifest, project report, questions, multilingual collection, reopen')
} catch(error) {
  console.error(errors)
  if (process.env.QA_OUTPUT) await page.screenshot({path:process.env.QA_OUTPUT+'/'+engine+'-project-error.png'})
  throw error
} finally { await browser.close() }
