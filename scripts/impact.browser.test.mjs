// Run against the disposable loopback service with real isolated-worker outputs.
import {createRequire} from 'node:module'
import {mkdir,readFile} from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const {chromium,webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4203'
const fixture = await readFile(new URL('../tests/fixtures/impact.ttl',import.meta.url))
const output = process.env.QA_OUTPUT || 'artifacts/impact'
await mkdir(output,{recursive:true})
for (const [engine,width] of [[chromium,1440],[webkit,390],[chromium,320]]) {
  const browser = await engine.launch()
  const page = await browser.newPage({viewport:{width,height:960}})
  page.setDefaultTimeout(20000)
  const errors = []
  page.on('pageerror',e=>errors.push(e.message))
  page.on('response',r=>{if(r.url().includes('/api/') && r.status() >= 400) errors.push(r.status())})
  const button = name => page.getByRole('button',{name,exact:true})
  const range = page.locator('.fix-row').filter({hasText:'Wrong kind of range'})
  const tick = range.locator('input[type="checkbox"]')
  const select = range.getByLabel('Proposed change')
  const impact = range.locator('.fix-impact')
  const saved = () => page.locator('.review-progress').getByText('Saved',{exact:true}).waitFor()
  const noApproval = async () => {
    assert.equal(await tick.isChecked(),false)
    assert.equal(await button('Save revised copy').isDisabled(),true)
  }
  try {
    await page.route('**/*',r=>r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
    await page.goto(origin+'/auth')
    await page.locator('[data-choice="reject"]').first().click({timeout:1500}).catch(()=>{})
    await page.locator('form[action="/auth/guest"] button').click()
    const form = page.locator('#upload-form')
    await form.locator('[name="reasoner"]').selectOption('off')
    for (const name of ['robot','ontocheck','iri_checks']) await form.locator('[name="'+name+'"]').uncheck()
    await page.locator('#ontology').setInputFiles({name:'impact.ttl',mimeType:'text/turtle',buffer:fixture})
    await page.locator('#build-submit').click()
    await page.locator('.fix-review > summary').click()
    await range.locator('summary').click()
    assert.match(await impact.locator('.resolved').innerText(),/Would resolve.*OR024/s)
    assert.match(await impact.locator('.introduced').innerText(),/Would introduce.*OR013/s)
    assert.equal(await range.locator('.diff-remove').count(),1)
    assert.equal(await range.locator('.diff-add').count(),0)
    await noApproval()
    assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
    await range.screenshot({path:output+'/impact-'+width+'.png'})
    await select.selectOption('1')
    assert.match(await impact.innerText(),/No new findings/)
    assert.equal(await range.locator('.diff-add').count(),1)
    await noApproval()
    await saved()
    await page.reload()
    await select.waitFor()
    assert.equal(await select.inputValue(),'1')
    await noApproval()
    await range.getByRole('button',{name:'Accept'}).click()
    assert(await tick.isChecked())
    await select.selectOption('0')
    await noApproval()
    const unchanged = page.locator('.fix-row').filter({hasText:'Extra spaces'})
    await unchanged.locator('summary').click()
    assert.deepEqual(await unchanged.locator('.impact-count').allTextContents(),['0','0'])
    await saved()

    if (width === 1440) {
      // Simulate older reports and the fallback if a worker exceeded its budget.
      for (const checked of [{},{unavailable:'timeout'}]) {
        await page.route('**/result',async route=>{
          const response=await route.fetch()
          const json=await response.json()
          json.web.suggestions.find(s=>s.rule==='OR024').checked=checked
          await route.fulfill({response,json})
        },{times:1})
        await page.reload()
        await impact.waitFor()
        assert.match(await impact.innerText(),checked.unavailable ? /took too long/ : /Run current checks/)
        assert.equal(await impact.locator('.impact-count').count(),0)
        await noApproval()
      }
      await page.reload()
      await impact.locator('.introduced').waitFor()
      await range.getByRole('button',{name:'Accept'}).click()
      await button('Save revised copy').click()
      await button('Check revised copy').waitFor()
      const review = page.locator('details').filter({hasText:'Changes to ontology-v1.ttl'})
      await review.locator('summary').click()
      assert.match(await review.innerText(),/OR024.*OR013/s)
    }
    assert.deepEqual(errors,[])
    console.log('PASS',engine.name(),width,'options, approval, resume, zero changes and layout')
  } finally { await browser.close() }
}
