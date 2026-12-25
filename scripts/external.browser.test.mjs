// Run against the disposable loopback API with a stub external runner.
import {createRequire} from 'node:module'
import {readFile} from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const browsers = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4203'
const fixture = await readFile(new URL('../tests/fixtures/external.ttl',import.meta.url))
for (const name of ['chromium','webkit']) {
  const browser = await browsers[name].launch()
  const errors = []
  let calls = 0
  try {
    const page = await browser.newPage({viewport: name === 'chromium' ? {width:1340,height:940} : {width:390,height:844}})
    page.setDefaultTimeout(8500)
    page.on('pageerror', e => errors.push(e.message))
    await page.context().addCookies([{url:origin,name:'ontoweb_session',value:process.env.LOCAL_TEST_SESSION}])
    await page.route('**/*', route => {
      const req = route.request()
      if (req.url().endsWith('/external/run')) calls++
      return req.url().startsWith(origin + '/') ? route.continue() : route.abort()
    })
    await page.goto(origin+'/app')
    await page.locator('[data-choice="reject"]').first().click()
    const form = page.locator('#upload-form')
    await form.locator('input[value="single"]').check()
    await form.locator('[name="reasoner"]').selectOption('off')
    for (const key of ['robot','ontocheck','iri_checks']) await form.locator('[name="'+key+'"]').uncheck()
    await page.locator('#ontology').setInputFiles({name:'external.ttl',mimeType:'text/turtle',buffer:fixture})
    await page.locator('#build-submit').click()
    const panel = page.locator('.external-checks')
    await panel.locator('summary').first().waitFor({timeout:30000})
    await panel.locator('summary').first().click()
    const rows = panel.locator('.external-row')
    const row = rows.first()
    const preview = row.getByText('Preview transfer')
    await preview.click()
    const send = row.getByText('Send and run check')
    assert.match(await row.locator('pre').innerText(),/GO_0008150/)
    assert.equal(await send.isDisabled(),true)
    await row.getByRole('checkbox').check()
    await row.getByText('Cancel').click()
    assert.equal(await rows.count(),4)
    await preview.click()
    assert.equal(await send.isDisabled(),true)
    assert.equal(calls,0)
    await row.getByRole('checkbox').check()
    if (process.env.QA_OUTPUT) await row.screenshot({path:process.env.QA_OUTPUT+'/'+name+'-external.png'})
    await send.click()
    await panel.getByText('Successful local test').waitFor()
    const endpoints = rows.last()
    await endpoints.getByText('Preview transfer').click()
    await endpoints.getByRole('checkbox').check()
    await endpoints.locator('[aria-haspopup]').click()
    await endpoints.getByRole('option').last().click()
    assert.equal(await endpoints.getByRole('checkbox').count(),0)
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false)
    await page.reload()
    await panel.locator('summary').first().click()
    await panel.getByText('Successful local test').waitFor()
    assert.equal(calls,1)
    assert.deepEqual(errors,[])
    console.log(name, 'passed, one confirmed transfer')
  } finally { await browser.close() }
}
