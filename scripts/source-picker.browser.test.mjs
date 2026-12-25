// Run against scripts/analytics-preview.py. All workspace requests are local fixtures.
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {mkdir} from 'node:fs/promises'
import {createRequire} from 'node:module'

const require = createRequire(import.meta.url)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.BASE_URL || 'http://127.0.0.1:4202'
const out = process.env.QA_OUTPUT || 'artifacts/analytics'
await mkdir(out, {recursive:true})
const ttl = '<https://example.org/a> <https://example.org/b> "Grüße" .\n'
const source = {'.ttl':'turtle','.owl':'xml','.rdf':'xml','.nt':'nt','.n3':'n3','.jsonld':'json-ld','.yaml':'linkml'}
function zip(entries, stored = false) {
  return execFileSync('python3',['-c',[
    'import io,json,sys,zipfile',
    'buffer=io.BytesIO()',
    'with zipfile.ZipFile(buffer,"w",compression=int(sys.argv[2])) as archive:',
    ' for name,text in json.loads(sys.argv[1]).items():',
    '  archive.writestr(name,text if isinstance(text,str) else b"x"*text)',
    'sys.stdout.buffer.write(buffer.getvalue())',
  ].join('\n'),JSON.stringify(entries),stored?'0':'8'])
}
const single = zip({'__MACOSX/._test.ttl':'ignored', 'nested/._test.ttl':'ignored', 'nested/test.ttl':ttl})
const multiple = zip({'schema.yaml':'other file','Vokabuläre/terms.TTL':ttl,'README.md':'unrelated'},true)
const corrupt = zip({'bad.ttl':ttl},true)
corrupt[corrupt.indexOf(Buffer.from(ttl))] ^= 1
const crowded = zip(Object.fromEntries(Array.from({length:2001},(_,i)=>[i+'.ttl',''])))
const encrypted = zip({'private.ttl':ttl})
encrypted[6] |= 1
encrypted[encrypted.indexOf(Buffer.from('PK\x01\x02'))+8] |= 1

for (const engine of [chromium,webkit]) {
  const browser = await engine.launch()
  try {
    const mobile = engine === webkit
    const page = await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1400,height:950}})
    page.setDefaultTimeout(7500)
    const errors = [], uploads = []
    page.on('pageerror',e=>errors.push(e.message))
    // WebKit's intercepted requests omit binary File bodies. Read the actual File
    // passed to fetch as well as checking the outgoing request and its filename.
    await page.addInitScript(()=>{
      const fetch = window.fetch
      window.fetch = async (url,options)=>{
        if (options?.body instanceof File) window.lastUpload = await options.body.text()
        return fetch(url,options)
      }
    })
    await page.route('**/*',route=>{
      const req = route.request()
      const url = new URL(req.url())
      const json = body=>route.fulfill({json:body})
      if (url.origin !== origin) return route.abort()
      if (url.pathname === '/api/config') return json({environment:'test',login_configured:true,max_upload_bytes:10485760})
      if (url.pathname === '/api/me') return json({user:{name:'Demo'},workspaces:[{id:'p',name:'Personal',kind:'personal'}],organisations_configured:true})
      if (url.pathname === '/api/build-options') return json({rules:{OR010:{title:'Label',description:'Give the term a label.',severity:'error'}},formats:source})
      if (url.pathname === '/api/workspaces/p/jobs') {
        if (req.method() === 'GET') return json({jobs:[]})
        const name = url.searchParams.get('filename')
        uploads.push({name,bytes:req.postDataBuffer()})
        return json({id:'job',profile:'rules',state:'queued',original_name:name})
      }
      return route.continue()
    })
    await page.goto(origin+'/assets/index.html#build')
    const reject = page.locator('[data-choice="reject"]')
    if (await reject.isVisible()) await reject.click()
    const field = id=>page.locator('#'+id)
    const valid = ()=>field('upload-form').evaluate(form=>form.checkValidity())
    async function choose(name,buffer=Buffer.from(ttl)) {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'),field('ontology').click()])
      assert.equal(await chooser.element().getAttribute('accept'),null)
      await chooser.setFiles({name,mimeType:'application/octet-stream',buffer})
    }
    async function submit(name) {
      assert.equal(await valid(),true)
      const n = uploads.length
      await field('upload-button').click()
      await page.waitForFunction(()=>location.hash === '#issues/job')
      assert.equal(uploads.length,n+1)
      assert.equal(uploads[n].name,name)
      assert.equal(await page.evaluate(()=>window.lastUpload),ttl)
      if (engine === chromium) assert.deepEqual(uploads[n].bytes,Buffer.from(ttl))
      await page.evaluate(()=>location.hash='build')
      await field('ontology').waitFor()
      assert.equal(await field('archive-field').isVisible(),false)
      assert.equal(await field('format-field').isVisible(),false)
    }
    const reasoner = page.locator('#run-options [name=reasoner]')
    await reasoner.selectOption('elk')
    await reasoner.selectOption('hermit')
    async function checkStyles(selector) {
      const bad = await page.locator(selector).evaluateAll(fields=>fields.filter(el=>{
        const style = getComputedStyle(el)
        return !['none','base-select'].includes(style.appearance) ||
          !style.backgroundImage.includes('svg') || parseFloat(style.minHeight)<36
      }).map(el=>el.id || el.name))
      assert.deepEqual(bad,[])
    }
    await checkStyles('#upload-form select')
    assert.ok(await reasoner.evaluate(el=>el.getBoundingClientRect().height >= 42))
    assert.equal(await field('file-filter').inputValue(),'all')
    await field('file-filter').selectOption('supported')
    const filter = (await field('ontology').getAttribute('accept')).split(',')
    for (const type of ['.ttl','text/turtle','.zip',...Object.keys(source)]) assert.ok(filter.includes(type))
    await field('file-filter').selectOption('all')
    await choose('example.ttl')
    assert.equal(await field('source-format').inputValue(),'turtle')
    await submit('example.ttl')
    await choose('example.ttl.txt')
    assert.equal(await valid(),false)
    await field('source-format').selectOption('turtle')
    await submit('example.ttl')
    await choose('sample.zip',single)
    await field('archive-field').waitFor()
    assert.equal(await field('archive-file').inputValue(),'0')
    assert.equal(await field('source-format').inputValue(),'turtle')
    await submit('test.ttl')
    await choose('project.ZIP',multiple)
    await field('archive-field').waitFor()
    assert.equal(await valid(),false)
    assert.equal(await field('archive-file').locator('option').count(),3)
    await field('archive-file').selectOption({label:'schema.yaml'})
    assert.equal(await field('source-format').inputValue(),'linkml')
    await field('archive-file').selectOption({label:'Vokabuläre/terms.TTL'})
    assert.equal(await field('source-format').inputValue(),'turtle')
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
    await field('file-source').scrollIntoViewIfNeeded()
    await page.screenshot({path:out+'/picker-'+engine.name()+'.png'})
    await submit('terms.TTL')
    for (const [bytes,pattern] of [
      [Buffer.from('bad ZIP'),/open/],
      [zip({'readme.md':'docs'}),/No supported/],
      [zip({'empty.ttl':''}),/empty/],
      [zip({'../escape.ttl':ttl}),/open/],
      [zip({'large.ttl':10485761}),/10 MiB/],
      [encrypted,/unencrypted/],
      [crowded,/2,000 entries/],
    ]) {
      await choose('invalid.zip',bytes)
      await page.waitForSelector('#source-status.error')
      assert.match(await field('source-status').textContent(),pattern)
      assert.equal(await valid(),false)
    }
    await field('source-saved').click()
    for (const id of ['ontology','archive-file','source-format']) assert.ok(await field(id).isDisabled())
    await field('source-new').click()
    await choose('damaged.zip',corrupt)
    await field('archive-field').waitFor()
    await field('upload-button').click()
    await page.waitForSelector('#source-status.error')
    assert.match(await field('source-status').textContent(),/Could not read/)
    assert.equal(uploads.length,4)
    await choose('replacement.TTL')
    await submit('replacement.TTL')
    await page.evaluate(()=>location.hash='settings')
    await page.locator('.settings-form').waitFor()
    await checkStyles('.settings-form select, .review-picker > button')
    await page.locator('.review-picker > button').first().click()
    await page.keyboard.press('Escape')
    assert.deepEqual(errors,[])
    console.log(engine.name(),'passed file chooser, format, ZIP, validation and upload checks')
  } finally { await browser.close() }
}
