// Run only against a disposable loopback deployment with a working job runner.
import {createRequire} from 'node:module'
import {readFile,mkdir} from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(import.meta.url)
const {chromium,webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'http://127.0.0.1:4203'
const fixture = await readFile(new URL('../tests/fixtures/example.ttl',import.meta.url))
const output = process.env.QA_OUTPUT || 'artifacts/toolkit'
await mkdir(output,{recursive:true})
for (const [engine,width] of [[chromium,1440],[webkit,390],[chromium,320]]) {
  const browser = await engine.launch()
  const page = await browser.newPage({viewport:{width,height:950}})
  const errors = []
  page.setDefaultTimeout(20000)
  page.on('pageerror', e => errors.push(e.message))
  page.on('response', r => { if (r.url().includes('/api/') && r.status() >= 400) errors.push(r.url() + ' ' + r.status()) })
  const button = name => page.getByRole('button',{name,exact:true})
  const capture = async name => {
    await page.screenshot({path:output + '/' + name + width + '.png',fullPage:true})
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,name+' overflow')
  }
  try {
    await page.route('**/*',r => r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
    await page.goto(origin+'/auth')
    await page.locator('[data-choice="reject"]').first().click({timeout:800}).catch(()=>{})
    await page.locator('form[action="/auth/guest"] button').click()
    await page.waitForSelector('#outputs input')
    await capture('source')
    const form = page.locator('#upload-form')
    await form.locator('input[value="single"]').check()
    await form.locator('[name="reasoner"]').selectOption('off')
    await form.locator('[name="robot"]').uncheck()
    await form.locator('[name="ontocheck"]').uncheck()
    await form.locator('[name="iri_checks"]').uncheck()
    await form.locator('summary').filter({hasText:'Built-in rules'}).click()
    await form.locator('[name="OR010"]').selectOption('info')
    await form.locator('summary').filter({hasText:'Built-in rules'}).click()
    await page.locator('#ontology').setInputFiles({name:'example.ttl',mimeType:'text/turtle',buffer:fixture})
    await page.locator('#build-submit').click()
    await page.waitForSelector('.fix-review[open]')
    await button('Select safe fixes').click()
    await capture('fix')
    for (const [title,value] of [['Add a title','Example ontology'],['Add a description','A collection of reports.'],['Add the creators','Test User'],['Add a license','']]) {
      const row = page.locator('.fix-row').filter({hasText:title}).first()
      await row.locator('input[type="checkbox"]').check()
      if (value) await row.locator('.fix-editor input, .fix-editor textarea').first().fill(value)
    }
    await button('Save revised copy and build docs').click()
    const html = page.getByText('ontology.html',{exact:true})
    await html.waitFor()
    await capture('revised')
    const file = await page.request.get(new URL(await html.getAttribute('href'),origin).href)
    assert.equal(file.status(),200)
    assert.match(file.headers()['content-disposition'],/attachment/)
    assert.match(await file.text(),/Example ontology/)
    assert.equal(await page.getByText('ontology-v1.ttl',{exact:true}).count(),1)
    if (width === 1440) {
      await button('Check revised copy').click()
      await page.getByText('Example ontology',{exact:true}).first().waitFor()
      await page.evaluate(()=>location.hash='compare')
      await button('Compare versions').click()
      await page.getByText('changes.html',{exact:true}).waitFor()
      await page.evaluate(()=>location.hash='interoperability')
      await page.locator('summary').filter({hasText:'Alignment settings'}).click()
      await page.locator('[name="tau"]').fill('0.78')
      await button('Assess alignment').click()
      await page.locator('summary').filter({hasText:'Settings used for this run'}).click()
      await page.getByText('0.78',{exact:true}).waitFor()
      await page.evaluate(()=>location.hash='issues')
      await page.getByText('Example ontology',{exact:true}).first().waitFor()
    }
    await button('Build from this input').click()
    assert.ok(await page.locator('#saved-input').inputValue())
    await form.locator('[value="myst"]').check()
    await form.locator('summary').filter({hasText:'Documentation'}).click()
    await form.locator('[name="require_metadata"]').uncheck()
    await page.locator('#build-submit').click()
    await page.getByText('myst.zip',{exact:true}).waitFor()
    await page.evaluate(()=>location.hash='settings')
    await button('Save defaults').waitFor()
    await capture('settings')
    await page.locator('.settings-form summary').first().click()
    await page.locator('.settings-form select[name="reasoner"]').selectOption('elk')
    await button('Save defaults').click()
    await page.evaluate(()=>location.hash='build')
    await page.reload()
    await page.waitForSelector('#outputs input')
    assert.equal(await form.locator('[name="reasoner"]').inputValue(),'elk')
    assert.deepEqual(errors,[])
    console.log('PASS',engine.name(),width,'upload, options, report, fix copy, portable HTML, saved input, MyST, defaults')
  } catch (e) {
    await page.screenshot({path:output + '/failure'+width+'.png'})
    console.log('ERROR',errors,page.url(),(await page.locator('body').innerText()).slice(0,1200))
    throw e
  } finally { await browser.close() }
}
