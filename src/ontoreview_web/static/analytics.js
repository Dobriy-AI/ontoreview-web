/* OntoReview measurements, following Dobriy AI's explicit opt-in model.
 * All event names and labels are authored vocabulary. Never collect DOM text,
 * inputs, filenames, account/workspace/job identifiers, queries or raw hashes.
 */
(() => {
  'use strict'
  if (window.OntoReviewAnalytics) return
  const VERSION = '2026-12-04.1'
  const KEY = 'ontoreview.analytics.v1'
  const TEST_KEY = 'ontoreview.analytics.test'
  const CAMPAIGN_KEY = 'ontoreview.analytics.campaign'
  const MAX_AGE = 180 * 86400 * 1000
  const HOSTS = new Set(['ontoreview.net', 'ontoreview.org'])
  const VIEWS = new Set(['build', 'issues', 'history', 'compare', 'interoperability', 'terms', 'settings', 'about', 'help'])
  const SECTIONS = new Set(['workflow', 'checks', 'sample', 'toolkit', 'faq', 'get-started', 'team', 'affiliations'])
  const SOURCES = new Set(['linkedin', 'newsletter', 'partner', 'qr', 'github', 'youtube'])
  const CAMPAIGNS = new Set(['ontoreview-launch', 'ontoreview-demo', 'research', 'workshop', 'developer-updates'])
  const PROFILES = ['rules', 'compare', 'interoperability']
  const EVENTS = {
    'workspace-ready': ['Application', ['guest', 'account']],
    'workspace-change': ['Application', ['workspace']],
    'assessment-start': ['Assessment', PROFILES],
    'assessment-queued': ['Assessment', PROFILES],
    'assessment-completed': ['Assessment', PROFILES],
    'assessment-failed': ['Assessment', PROFILES],
    'assessment-seconds': ['Assessment', PROFILES],
    'assessment-deleted': ['Assessment', ['assessment']],
    'form-error': ['Assessment', ['validation', 'network', 'server', 'rate-limit', 'session', 'unknown']],
    'api-error': ['Reliability', ['validation', 'network', 'server', 'rate-limit', 'session', 'unknown']],
    'video-open': ['Video', ['walkthrough']],
    'video-close': ['Video', ['walkthrough']],
    'video-fit': ['Video', ['full', 'fill']],
    'command-copy': ['Action', ['success', 'manual']],
    'toolkit-tab': ['Demo', ['repair', 'documentation', 'compare']],
    'sample-filter': ['Demo', ['all', 'error', 'warning', 'info']],
  }
  const store = {
    get(key) { try { return localStorage.getItem(key) } catch { return null } },
    set(key, value) { try { localStorage.setItem(key, value) } catch {} },
  }
  const test = new URLSearchParams(location.search).get('analytics_test')
  if (test === '1') store.set(TEST_KEY, '1')
  if (test === '0') store.set(TEST_KEY, '0')
  function valid(value) {
    return value?.version === VERSION && typeof value.analytics === 'boolean' &&
      Number.isFinite(value.updatedAt) && Number.isFinite(value.expiresAt) &&
      value.updatedAt <= Date.now() + 60000 && value.expiresAt > Date.now() &&
      value.expiresAt <= value.updatedAt + MAX_AGE
  }
  function read() { try { const v = JSON.parse(store.get(KEY)); return valid(v) ? v : null } catch { return null } }
  let choice = read(), tracker = null, loading = null, lastPage = null, panel, returnFocus
  let count = 0, recent = new Map(), scrollMarks = new Set(), timeMarks = new Set()
  let activeSeconds = 0, lastActive = 0, lastTick = Date.now(), scrollTimer
  let impressionObserver, targets = new Map(), impressions = new Set(), performanceObservers = []
  function pageCategory() {
    const path = location.pathname.replace(/\/$/, '') || '/'
    if (path === '/app') {
      const view = location.hash.slice(1).split('/')[0]
      return '/app/' + (VIEWS.has(view) ? view : 'build')
    }
    return ['/', '/about', '/imprint', '/privacy', '/auth'].includes(path) ? path : null
  }
  function permitted() {
    return HOSTS.has(location.hostname) && location.protocol === 'https:' &&
      pageCategory() !== null && !document.querySelector('input[type="password"]') &&
      valid(choice) && choice.analytics && navigator.webdriver !== true && store.get(TEST_KEY) !== '1'
  }
  function enabled() { return permitted() && !!tracker }
  function safeReferrer() { try { return document.referrer ? new URL(document.referrer).origin + '/' : '' } catch { return '' } }
  function campaign() {
    if (!permitted()) return 'none'
    const query = new URLSearchParams(location.search), source = query.get('utm_source')
    let value
    try {
      if (SOURCES.has(source)) {
        value = {name: source + ':' + (CAMPAIGNS.has(query.get('utm_campaign')) ? query.get('utm_campaign') : 'unspecified'), expires: Date.now() + 1800000}
        sessionStorage.setItem(CAMPAIGN_KEY, JSON.stringify(value))
      } else value = JSON.parse(sessionStorage.getItem(CAMPAIGN_KEY))
      const [s, c] = String(value?.name).split(':')
      if (value?.expires > Date.now() && SOURCES.has(s) && (CAMPAIGNS.has(c) || c === 'unspecified')) return value.name
      sessionStorage.removeItem(CAMPAIGN_KEY)
    } catch {}
    return 'none'
  }
  function dimensions() {
    if (!tracker) return
    const page = pageCategory()
    const values = [page?.startsWith('/app/') ? 'application' : page === '/auth' ? 'entry' : 'website', campaign(), page, VERSION, innerWidth < 768 ? 'mobile' : innerWidth < 1024 ? 'tablet' : 'desktop']
    values.forEach((value, i) => tracker.setCustomDimension(i + 1, value))
  }
  function resetMeasurements() {
    count = 0; recent = new Map(); scrollMarks = new Set(); timeMarks = new Set()
    activeSeconds = 0; lastActive = 0; lastTick = Date.now()
    targets.clear(); impressions.clear(); impressionObserver?.disconnect()
    for (const observer of performanceObservers) observer.disconnect()
    performanceObservers = []
    clearTimeout(scrollTimer); scrollTimer = null
  }
  function emit(category, action, label, value) {
    if (!enabled()) return
    try {
      pageview()
      const key = [category, action, label, value].join('|'), now = Date.now()
      if (count >= 150 || now - (recent.get(key) || 0) < 500) return
      recent.set(key, now); count++
      dimensions()
      tracker.trackEvent(category, action, label, Number.isFinite(value) ? Math.min(120000, Math.max(0, Math.round(value))) : undefined)
    } catch { /* Optional reporting must never interrupt the product. */ }
  }
  function track(action, label, value) {
    const schema = Object.hasOwn(EVENTS, action) ? EVENTS[action] : null
    if (schema && schema[1].includes(label)) emit(schema[0], action, label, value)
  }
  function clearCookies() {
    for (const item of document.cookie.split(';')) {
      const name = item.trim().split('=')[0]
      if (!/^(?:_pk_|mtm_consent|mtm_cookie_consent|mtm_consent_removed)/.test(name)) continue
      for (const domain of ['', '; Domain=' + location.hostname, '; Domain=.' + location.hostname]) {
        document.cookie = name + '=; Path=/; Max-Age=0; Secure; SameSite=Lax' + domain
      }
    }
  }
  function stop() {
    lastPage = null; resetMeasurements()
    if (tracker) {
      try { tracker.disableHeartBeatTimer(); tracker.forgetConsentGiven(); tracker.requireConsent(); tracker.disableCookies(); tracker.deleteCookies() } catch {}
      tracker = null
    }
    clearCookies()
    try { sessionStorage.removeItem(CAMPAIGN_KEY) } catch {}
  }
  function pageview() {
    if (!enabled()) return
    const page = pageCategory()
    if (page === lastPage) return
    lastPage = page
    resetMeasurements()
    tracker.setCustomUrl(location.origin + page)
    tracker.setDocumentTitle('OntoReview ' + page)
    tracker.setReferrerUrl(safeReferrer())
    dimensions()
    tracker.trackPageView()
    measurements()
  }
  async function start() {
    if (!permitted()) return stop()
    if (!loading) {
      loading = new Promise((resolve, reject) => {
        const script = document.createElement('script')
        script.src = '/assets/matomo.js'; script.async = true
        script.onload = resolve
        script.onerror = () => { script.remove(); reject(new Error('Analytics unavailable')) }
        document.head.append(script)
      }).catch(() => { loading = null })
    }
    await loading
    if (!permitted()) return stop()
    if (!window.Matomo) return
    try {
      if (!tracker) {
        tracker = window.Matomo.getTracker('https://matomo.dobriy.ai/matomo.php', '33')
        tracker.requireConsent()
        // Match dobriy.ai: explicit acceptance controls analytics, including DNT/GPC browsers.
        tracker.setDoNotTrack(false)
        tracker.disableCampaignParameters()
        tracker.setCustomUrl(location.origin + pageCategory())
        tracker.setReferrerUrl(safeReferrer())
        tracker.setRequestMethod('POST')
        tracker.setSecureCookie(true); tracker.setCookieSameSite('Lax'); tracker.setCookiePath('/')
        tracker.setVisitorCookieTimeout(MAX_AGE / 1000); tracker.setReferralCookieTimeout(MAX_AGE / 1000); tracker.setSessionCookieTimeout(1800)
        tracker.setConsentGiven()
        // setConsentGiven can enable this again, so disable it afterwards.
        tracker.disableBrowserFeatureDetection()
      }
      pageview()
      window.dispatchEvent(new Event('ontoreview-analytics-ready'))
    } catch { stop() }
  }
  function changed() {
    if (permitted()) void start(); else stop()
    render()
    window.dispatchEvent(new CustomEvent('ontoreview-analytics-change', {detail: {accepted: permitted()}}))
  }
  function choose(analytics) {
    const now = Date.now()
    choice = {version: VERSION, analytics: analytics === true, updatedAt: now, expiresAt: now + MAX_AGE}
    store.set(KEY, JSON.stringify(choice))
    if (panel) panel.hidden = true
    changed()
    returnFocus?.focus?.()
  }
  function render() {
    if (!panel) return
    if (!valid(choice)) panel.hidden = false
    panel.querySelector('[role="status"]').textContent = valid(choice)
      ? choice.analytics ? 'Analytics is enabled. You can change your choice at any time.' : 'Optional analytics is off.'
      : 'Analytics stays off until you accept.'
  }
  function mount() {
    const host = document.createElement('div')
    host.id = 'ontoreview-privacy'
    host.innerHTML = `<section class="analytics-panel" role="dialog" aria-modal="false" aria-labelledby="analytics-title" aria-describedby="analytics-description" hidden>
      <svg class="analytics-mark" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6l-8-3ZM8 12l3 3 5-6"/></svg>
      <h2 id="analytics-title">Help improve OntoReview</h2>
      <p id="analytics-description">With your permission, Matomo measures visits, clicks, scrolling, active time, video controls, assessment outcomes, downloads and performance. It never receives your ontology content, filenames, searches or account details.</p>
      <p>Your choice applies to this site and browser for 180 days. <a href="/privacy">Privacy and cookie details</a></p>
      <p class="analytics-status" role="status" aria-live="polite"></p>
      <div class="analytics-actions"><button type="button" data-choice="reject">Reject optional</button><button type="button" data-choice="accept">Accept analytics</button></div>
    </section>`
    document.body.append(host)
    panel = host.querySelector('section')
    host.querySelector('[data-choice="reject"]').onclick = () => choose(false)
    host.querySelector('[data-choice="accept"]').onclick = () => choose(true)
    render()
  }
  function open() {
    returnFocus = document.activeElement
    panel.hidden = false; render(); panel.querySelector('button').focus()
  }
  window.OntoReviewAnalytics = Object.freeze({track, isEnabled: enabled, open, choose, version: VERSION})
  window.addEventListener('storage', event => { if (event.key === KEY || event.key === TEST_KEY || event.key === null) { choice = read(); if (panel) panel.hidden = valid(choice); changed() } })
  window.addEventListener('hashchange', () => { if (permitted()) pageview(); else stop() })
  window.addEventListener('pageshow', () => changed())
  document.addEventListener('visibilitychange', () => {
    lastTick = Date.now()
    if (!document.hidden) { if (valid(choice) && !valid(read())) choice = null; changed() }
  })
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && valid(choice) && panel && !panel.hidden) { panel.hidden = true; returnFocus?.focus?.() }
  })
  function region(target) {
    return target.closest('header') ? 'header' : target.closest('footer') ? 'footer' : target.closest('nav,aside') ? 'navigation' : 'content'
  }
  function action(target) {
    if (target.matches('[data-featurehub-trigger]')) return 'feedback'
    if (target.matches('.hero-video-play')) return 'watch-walkthrough'
    if (target.matches('#copy-command')) return 'install-command'
    if (target.matches('[data-image]')) return 'expand-screenshot'
    if (target.matches('.menu-toggle')) return 'menu'
    const path = target.getAttribute('href')
    return path === '/app' ? 'use-ontoreview' : path === '/auth/login' ? 'sign-in' : path === '/auth/register' ? 'register' : path === '/auth' ? 'account-entry' : null
  }
  function safeLinkOrigin(url) {
    return url.origin === location.origin || !pageCategory()?.startsWith('/app/') ||
      ['github.com', 'www.youtube.com', 'okat.at', 'featurehub.dobriy.ai'].includes(url.hostname)
  }
  function click(event) {
    const target = event.target.closest?.('a,button,summary,[role="tab"]')
    if (!target) return
    if (target.matches('[data-analytics-settings]')) { event.preventDefault(); open(); return }
    if (!event.isTrusted || !enabled() || target.closest('#ontoreview-privacy')) return
    const name = action(target)
    if (name) emit('Action', name, region(target))
    if (target.matches('a[href]')) {
      let url
      try { url = new URL(target.href, location.href) } catch { return }
      if (url.protocol === 'mailto:') { emit('Contact', 'email', region(target)); return }
      if (!/^https?:$/.test(url.protocol)) return
      const download = url.pathname.match(/^\/api\/workspaces\/[^/]+\/jobs\/[^/]+\/download\/(input|result)$/)
      if (url.origin === location.origin && download) {
        emit('Download', download[1] + '-download', 'assessment')
        tracker.trackLink(location.origin + '/download/' + download[1], 'download')
      } else if (target.hasAttribute('download') || /\.(pdf|zip|csv|json|ttl|rdf|owl)$/i.test(url.pathname)) {
        emit('Download', 'public-download', region(target))
        if (safeLinkOrigin(url)) tracker.trackLink(url.origin + '/download', 'download')
      } else if (url.origin !== location.origin) {
        emit('Navigation', 'external', url.hostname === 'www.youtube.com' ? 'youtube' : url.hostname === 'github.com' ? 'github' : 'external')
        // App reports can contain user-supplied ontology IRIs. Never expose them.
        if (safeLinkOrigin(url)) tracker.trackLink(url.origin + '/', 'link')
      } else if (SECTIONS.has(url.hash.slice(1))) emit('Navigation', 'section', url.hash.slice(1))
    } else if (target.matches('summary')) emit('Control', 'disclosure', pageCategory()?.startsWith('/app/') ? 'report' : 'website')
  }
  document.addEventListener('click', click, true)
  document.addEventListener('auxclick', event => { if (event.button === 1) click(event) }, true)
  document.addEventListener('submit', event => {
    if (event.isTrusted && event.target.id === 'guest-form') emit('Action', 'guest-entry', 'entry')
  }, true)
  function measurements() {
    if (!enabled()) return
    if (window.IntersectionObserver) {
      impressionObserver = new IntersectionObserver(entries => {
        for (const entry of entries) {
          const item = targets.get(entry.target)
          if (item) { item.visible = entry.isIntersecting && entry.intersectionRatio >= 0.5; item.since = item.visible ? Date.now() : 0 }
        }
      }, {threshold: [0, 0.5]})
      for (const target of document.querySelectorAll('a,button')) {
        const name = action(target)
        if (!name || name === 'menu') continue
        targets.set(target, {name, since: 0}); impressionObserver.observe(target)
      }
    }
    const nav = performance.getEntriesByType('navigation')[0]
    if (nav) {
      emit('Performance', 'ttfb-ms', 'document', nav.responseStart)
      if (nav.loadEventEnd) emit('Performance', 'load-ms', 'document', nav.loadEventEnd)
    }
    if (!window.PerformanceObserver) return
    const observe = (type, callback, options = {}) => {
      try { const observer = new PerformanceObserver(list => { if (enabled()) callback(list.getEntries()) }); observer.observe({type, ...options}); performanceObservers.push(observer) } catch {}
    }
    // Observe only activity after consent. No buffered pre-consent interactions.
    observe('largest-contentful-paint', entries => emit('Performance', 'lcp-ms', 'document', entries.at(-1).startTime))
    let shifts = 0
    observe('layout-shift', entries => { for (const item of entries) if (!item.hadRecentInput) shifts += item.value; if (shifts) emit('Performance', 'layout-shift-milli', 'since-consent', shifts * 1000) })
    observe('event', entries => { const ms = Math.max(...entries.map(item => item.duration)); if (ms >= 104) emit('Performance', 'slow-interaction-ms', 'interface', ms) }, {durationThreshold: 104})
  }
  for (const type of ['pointerdown', 'keydown', 'scroll']) window.addEventListener(type, event => { if (event.isTrusted && enabled()) lastActive = Date.now() }, {passive: true})
  window.addEventListener('scroll', () => {
    if (!enabled() || scrollTimer) return
    scrollTimer = setTimeout(() => {
      scrollTimer = null
      const max = document.documentElement.scrollHeight - innerHeight
      if (!enabled() || max <= 0 || scrollY < 1) return
      const percent = Math.min(100, Math.round(scrollY / max * 100))
      for (const mark of [25, 50, 75, 100]) if (percent >= mark && !scrollMarks.has(mark)) { scrollMarks.add(mark); emit('Engagement', 'scroll-depth', pageCategory(), mark) }
    }, 250)
  }, {passive: true})
  setInterval(() => {
    const now = Date.now(), delta = Math.min(2, (now - lastTick) / 1000)
    lastTick = now
    if (!permitted()) { if (tracker) { stop(); render() } return }
    if (!enabled() || document.hidden) { for (const item of targets.values()) item.since = 0; return }
    if (now - lastActive < 30000) activeSeconds += delta
    for (const mark of [15, 30, 60, 120, 300]) if (activeSeconds >= mark && !timeMarks.has(mark)) { timeMarks.add(mark); emit('Engagement', 'active-seconds', pageCategory(), mark) }
    for (const [target, item] of targets) {
      if (!item.visible) continue
      if (!item.since) item.since = now
      const key = item.name + ':' + region(target), style = getComputedStyle(target)
      if (now - item.since >= 1000 && !impressions.has(key) && target.getClientRects().length && style.visibility !== 'hidden' && style.opacity !== '0') {
        impressions.add(key); emit('Visibility', item.name, region(target))
      }
    }
  }, 1000)
  window.addEventListener('error', event => {
    emit('Reliability', 'error', event.target instanceof HTMLImageElement ? 'image' : event.target instanceof HTMLScriptElement ? 'script' : 'javascript')
  }, true)
  window.addEventListener('unhandledrejection', () => emit('Reliability', 'error', 'unhandled-promise'))
  mount(); changed()
})()
