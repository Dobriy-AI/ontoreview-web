// Run against a disposable loopback service with the pinned offline classifier installed.
import {createRequire} from 'node:module'
import {readFile} from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const browsers = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4203'
const sleep = ms => new Promise(resolve => setTimeout(resolve,ms))
for (const name of ['chromium','webkit']) {
  const browser = await browsers[name].launch()
  const errors = []
  const page = await browser.newPage({viewport: name === 'chromium' ? {width:1400,height:950} : {width:390,height:844}})
  page.setDefaultTimeout(10000)
  try {
    page.on('pageerror', e => errors.push(e.message))
    await page.route('**/*', route => route.request().url().startsWith(origin + '/') ? route.continue() : route.abort())
    const headers = {Origin:origin}
    const request = page.request
    const auth = await request.post(origin + '/auth/guest',{headers,maxRedirects:0})
    assert.equal(auth.status(),303)
    const me = await (await request.get(origin+'/api/me')).json()
    const base = origin + '/api/workspaces/' + me.workspaces[0].id
    const opts = {reasoner:'off',iri_checks:false,robot:false,ontocheck:false}
    const report = async id => {
      for (let i=0;i<120;i++) {
        const job = await (await request.get(base + '/jobs/' + id)).json()
        if (job.state === 'completed') return (await request.get(base+'/jobs/'+id+'/result')).json()
        assert.notEqual(job.state,'failed')
        await sleep(500)
      }
      throw Error('Job timed out')
    }
    for (const file of ['physics.ttl','ecology.ttl','study-design.ttl']) {
      const data = await readFile(new URL('../tests/fixtures/'+file,import.meta.url))
      const upload = await request.post(base + '/jobs?filename=' + file,{data,headers:{...headers,'x-ontoreview-options':JSON.stringify(opts)}})
      assert.equal(upload.status(),201)
      await report((await upload.json()).id)
    }
    await page.goto(origin+'/app#interoperability')
    await page.locator('[data-choice="reject"]').first().click()
    const button = name => page.getByRole('button',{name,exact:true})
    await page.locator('input[value="si"]').check()
    await button('Add reference').click()
    assert.equal(await page.locator('.score-source').count(),3)
    assert.equal(await button('Add reference').isDisabled(),true)
    assert.match(await page.locator('.score-source').first().innerText(),/study-design.ttl/)
    if (name==='webkit') {
      const source = page.locator('.score-source').first()
      await source.locator('[aria-haspopup]').last().click()
      await source.getByRole('option').filter({hasText:'Computer and information sciences'}).click()
    }
    if (process.env.QA_OUTPUT) await page.locator('.score-modes').locator('..').screenshot({path:process.env.QA_OUTPUT+'/'+name+'-choices.png'})
    const queued = page.waitForResponse(r=>r.url().endsWith('/analyses') && r.request().method()==='POST')
    await button('Calculate CDI and SI').click()
    const response = await queued
    assert.equal(response.status(),201)
    const result = await report((await response.json()).id)
    assert.equal(result.summary.si,2)
    assert.equal(result.summary.align,0.9)
    assert(Math.abs(result.summary.cdi - 0.5068224669239747)<0.00001)
    const panel = page.locator('.score-report')
    await panel.waitFor({timeout:30000})
    assert.match(await panel.innerText(),/0.507/)
    assert.match(await panel.innerText(),/Biological sciences/)
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
    if (process.env.QA_OUTPUT) await panel.screenshot({path:process.env.QA_OUTPUT+'/'+name+'-scores.png'})
    await panel.getByText('Model and reference versions',{exact:true}).click()
    assert((await panel.innerText()).includes(result.inputs[2].sha256))
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
    assert.deepEqual(errors,[])
    console.log(name, 'passed, alignment, CDI, SI and snapshots')
  } catch (error) {
    console.error(errors)
    if (process.env.QA_OUTPUT) await page.screenshot({path:process.env.QA_OUTPUT+'/'+name+'-score-error.png'})
    throw error
  } finally { await browser.close() }
}
