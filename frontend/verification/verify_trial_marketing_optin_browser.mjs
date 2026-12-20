// /trial wizard: an address that unsubscribed from BetterCricket marketing is offered ONE optional, unticked tip line, only
// after the emailed code checks out. Registration is never blocked either way.
//
//   npx vite build && npx vite preview --port 5207 &
//   PW_CHROMIUM=/opt/pw-browsers/chromium node frontend/verification/verify_trial_marketing_optin_browser.mjs [baseUrl]
//
// Measured on the real screen, API stubbed at the network layer: the line is absent when the server says the address is
// subscribed (and the submit carries no marketing_opt_in), present and unticked when it says unsubscribed, with the exact
// wording and the helper text; submitting it unticked sends marketing_opt_in:false, ticking it sends true; the wizard
// still completes both ways; 390px has no sideways scroll on the terms step.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://127.0.0.1:5207'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || '/tmp'
let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}
async function section(name, fn) {
  try { await fn() } catch (e) { fail++; console.log(`FAIL ${name} did not complete  ${String(e.message || e).split('\n')[0].slice(0, 160)}`) }
}
const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

const CLUB = { id: 'CA-NEW', playHQId: 'PH-NEW', name: 'Brand New Cricket Club', already_registered: false }

async function openWizard({ width = 1300, unsub = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const seen = { validate: [], send: [], check: [], steps: [], submit: [] }
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const p = new URL(req.url()).pathname.replace(/^\/api/, '')
    const json = (b, code = 200) => route.fulfill({ status: code, contentType: 'application/json', body: JSON.stringify(b) })
    const body = () => { try { return JSON.parse(req.postData() || '{}') } catch { return {} } }
    if (/\/auth\/me/.test(p)) return json({ detail: 'no' }, 401)
    if (/public\/self-serve\/status/.test(p)) return json({ enabled: true, default_trial_days: 14 })
    if (/public\/self-serve\/search/.test(p)) return json([CLUB])
    if (/public\/teaser\/by-club/.test(p)) return json({ found: false })
    if (/public\/teaser\//.test(p)) return json({ club: { name: CLUB.name }, claim: { ca_org_id: CLUB.id, name: CLUB.name }, registered: null })
    if (/self-serve\/prepare/.test(p)) return json({ org_id: CLUB.id, name: CLUB.name, short_name: 'Brand New', slug: 'brand-new-cricket-club' })
    if (/self-serve\/validate-admin/.test(p)) {
      const b = body(); seen.validate.push(b)
      const ok = !!(b.first_name || '').trim() && /@/.test(b.email || '')
      return json({ valid: ok, returning_admin: false, errors: ok ? {} : {}, normalised: { username: b.email, email: b.email } })
    }
    if (/verify-email\/send/.test(p)) { seen.send.push(body()); return json({ sent: true }) }
    if (/verify-email\/check/.test(p)) { seen.check.push(body()); return json({ verified: true, marketing_unsubscribed: unsub }) }
    if (/self-serve\/acknowledge/.test(p)) return json({ accepted: true })
    if (/self-serve\/submit/.test(p)) { seen.submit.push(body()); return json({ status: 'completed', org_id: 'o1', user_id: 'u1', returning_admin: false, redirect: '/admin', username: 'sam@club.example' }) }
    if (/self-serve\/track-step/.test(p)) { seen.steps.push(body()); return json({}) }
    return json({})
  })
  await page.goto(`${BASE}/trial?teaser=TokenForNewClub0001`)
  return { page, ctx, seen }
}


async function walk(page, seen) {
  await page.getByTestId('claim-club').click()
  await page.getByLabel('First name').fill('Sam')
  await page.getByLabel('Email address').fill('sam@club.example')
  await page.getByText('All details valid').waitFor()
  await page.getByRole('button', { name: 'CONTINUE' }).click()
  const code = page.locator('input[inputmode=numeric]')
  await code.waitFor()
  await code.fill('1234')
  await page.getByText('Privacy Policy').waitFor()
}
const tick = async (page) => {
  const boxes = page.locator('[role=dialog] input[type=checkbox]:not([disabled]):not([data-testid=marketing-optin-box])')
  for (let i = 0; i < await boxes.count(); i++) await boxes.nth(i).check()
}
const finish = async (page, seen) => {
  await page.getByRole('button', { name: 'CONTINUE' }).click()
  const pw = page.locator('input[type=password]')
  await pw.nth(0).fill('Str0ng!Passw0rd#1'); await pw.nth(1).fill('Str0ng!Passw0rd#1')
  await page.evaluate(() => { window.location.assign = () => {} })
  await page.getByRole('button', { name: /START 14 DAY FREE TRIAL/ }).click()
  await page.getByText('Taking you to your dashboard').waitFor()
  await page.waitForTimeout(200)
  return seen.submit[0] || {}
}

await section('subscribed address: no line', async () => {
  const { page, ctx, seen } = await openWizard({ unsub: false })
  await walk(page, seen)
  ck('no tip line for an address that never unsubscribed', (await page.getByTestId('marketing-optin').count()) === 0)
  await tick(page)
  const sub = await finish(page, seen)
  ck('registration completes and the submit carries no marketing_opt_in', !('marketing_opt_in' in sub), JSON.stringify(Object.keys(sub)))
  await ctx.close()
})

await section('unsubscribed address, left unticked', async () => {
  const { page, ctx, seen } = await openWizard({ unsub: true })
  await walk(page, seen)
  const line = page.getByTestId('marketing-optin')
  ck('the tip line shows on the terms step', (await line.count()) === 1 && await line.isVisible())
  const box = page.getByTestId('marketing-optin-box')
  ck('it is unticked by default', (await box.isChecked()) === false)
  const lt = (await line.innerText()).replace(/\s+/g, ' ')
  ck('it has the exact wording', lt.includes('Send me tips for getting the most from my trial, plus occasional BetterCricket news and offers. Unsubscribe any time. Account and security emails are always sent.'), lt)
  ck('the helper text says what unticked still gives', /If you leave this unticked, you will not get marketing\. You will still get account and security emails/.test(lt), lt)
  ck('no dash characters in the new text', !/[\u2013\u2014]/.test(lt), lt)
  await tick(page)
  const sub = await finish(page, seen)
  ck('registration is not blocked by leaving it unticked', sub.email === 'sam@club.example')
  ck('the submit says the person declined', sub.marketing_opt_in === false, JSON.stringify(sub.marketing_opt_in))
  await ctx.close()
})

await section('unsubscribed address, ticked', async () => {
  const { page, ctx, seen } = await openWizard({ unsub: true })
  await walk(page, seen)
  await tick(page)
  await page.getByTestId('marketing-optin-box').check()
  const sub = await finish(page, seen)
  ck('the submit says the person opted in', sub.marketing_opt_in === true, JSON.stringify(sub.marketing_opt_in))
  await ctx.close()
})

await section('390px', async () => {
  const { page, ctx, seen } = await openWizard({ width: 390, unsub: true })
  await walk(page, seen)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px terms step with the tip line: no sideways scroll', over <= 0, String(over))
  await page.screenshot({ path: `${SHOTS}/trial-optin-390.png` })
  await ctx.close()
})

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
