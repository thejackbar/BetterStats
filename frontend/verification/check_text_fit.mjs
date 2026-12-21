// Text fit across every BetterPosts layout: renders each layout-parts fixture in Chromium with the real Google
// fonts, at square, portrait and story, once with the fixture's own data and once with long real-world names
// (sponsor-named grades and clubs, hyphenated surnames, "45* (55)" and "3/18 (4.0)" lines), and prints every
// OVERLAP, WRAP (a figure broken over two lines), CLIPPED (cut with no ellipsis) and OUTSIDE (past the post's
// edge) it finds. A clean layout prints `OK`.
//
//   node verification/check_text_fit.mjs [ID ...]
//   PINCH=1 also audits the post as a phone exports it (boxes pinned, text 2.5% wider; see __pinch).
//   EXPORT_PAIR=1 exports each post twice (with and without the release) and fails if the PNGs differ.
//   GROW=0.015 sets how much wider (default 0.025).
//   PINCH=raw does the same without the export's release of text boxes: the control.
//   env: SIZES=square,portrait,story  LONG=0|1|both  SHOTS=dir  EXPORT=1 (with SHOTS, also save the real PNG export)  FONT='Archivo Black' (a club display font; wide ones find more)
//
// Exit status is non-zero when anything is found.
import { build } from 'esbuild'
import { chromium } from 'playwright'
import { fileURLToPath } from 'node:url'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import path from 'node:path'
import os from 'node:os'

const here = path.dirname(fileURLToPath(import.meta.url))
const tmp = path.join(process.env.TMPDIR || os.tmpdir(), `check_text_fit.${process.pid}`)
mkdirSync(tmp, { recursive: true })
await build({
  entryPoints: [path.join(here, 'check_text_fit.jsx')], bundle: true, format: 'iife', outfile: path.join(tmp, 'b.js'),
  jsx: 'automatic', loader: { '.jsx': 'jsx', '.js': 'jsx', '.png': 'dataurl', '.svg': 'dataurl', '.css': 'empty' },
  define: { 'import.meta.env': JSON.stringify({ VITE_APP: '', MODE: 'production', DEV: false, PROD: true, BASE_URL: '/' }), 'process.env.NODE_ENV': '"production"' },
  logLevel: 'error', nodePaths: [path.join(here, '..', 'node_modules')],
})
const fontHref = readFileSync(path.join(here, '..', 'index.html'), 'utf8').match(/href="(https:\/\/fonts\.googleapis\.com\/css2[^"]+)"/)[1].replace(/&amp;/g, '&')
writeFileSync(path.join(tmp, 'index.html'), `<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="${fontHref}">
<style>html,body{margin:0;background:#000}body{--social-display-font:'${process.env.FONT || 'Anton'}',sans-serif;--social-display-font-weight:400}#root{position:relative}</style></head>
<body><div id="root"></div><div id="pinch" style="position:absolute;left:0;top:0"></div><script src="b.js"></script></body></html>`)

const SIZE = { square: [1080, 1080], portrait: [1080, 1350], story: [1080, 1920] }
const sizes = (process.env.SIZES || 'square,portrait,story').split(',')
const longs = { 0: [false], 1: [true], both: [false, true] }[process.env.LONG || 'both']
const SHOTS = process.env.SHOTS || ''
const PINCH = process.env.PINCH || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const browser = await chromium.launch(EXECUTABLE && existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1200, height: 2000 } })
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
// Google fonts through curl (the sandbox browser does not trust the egress proxy), cached on disk.
await page.route(/fonts\.(googleapis|gstatic)\.com/, async (route) => {
  const url = route.request().url()
  const file = path.join(os.tmpdir(), 'fontcache', createHash('sha1').update(url).digest('hex'))
  try {
    if (!existsSync(file)) {
      mkdirSync(path.dirname(file), { recursive: true })
      writeFileSync(file, execFileSync('curl', ['-s', '-m', '60', '-A', route.request().headers()['user-agent'] || 'Mozilla/5.0 Chrome/120', url], { maxBuffer: 50e6 }))
    }
    return route.fulfill({ status: 200, contentType: /googleapis/.test(url) ? 'text/css' : 'font/woff2', body: readFileSync(file), headers: { 'access-control-allow-origin': '*' } })
  } catch { return route.abort() }
})
await page.goto('file://' + path.join(tmp, 'index.html'))
await page.waitForFunction(() => window.__ids)
if (process.env.DEBUG_FIT) await page.evaluate(() => { window.__debugFit = true })
await page.evaluate((f) => Promise.all([`40px '${f}'`, "40px 'Anton'", "20px 'JetBrains Mono'", "20px 'Inter'"].map((q) => document.fonts.load(q))), process.env.FONT || 'Anton')
const only = process.argv.slice(2)
const ids = (await page.evaluate(() => window.__ids)).filter((id) => !only.length || only.includes(id)).sort()

let bad = 0
for (const id of ids) {
  const own = await page.evaluate((i) => window.__sizes(i), id)
  const list = own ? own.map(([w, h]) => { const k = `${w}x${h}`; SIZE[k] = [w, h]; return k }) : sizes
  for (const s of list) for (const long of longs) {
    const tag = `${id} ${s}${long ? ' long' : ''}`
    let res
    try {
      await page.evaluate(([i, w, h, l]) => window.__render(i, w, h, l), [id, ...SIZE[s], long])
      await page.evaluate(() => document.fonts.ready.then(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))))
      res = await page.evaluate(() => window.__audit())
      if (PINCH) {
        await page.evaluate((raw) => window.__pinch(raw[0], raw[1]), [PINCH === 'raw', Number(process.env.GROW || 0.025)])
        const p = await page.evaluate(() => window.__audit('pinch'))
        res.problems.push(...p.problems.filter((x) => !res.problems.includes(x)).map((x) => `export: ${x}`))
        await page.evaluate(() => document.getElementById('pinch').replaceChildren())
      }
    } catch (e) { res = { problems: [`ERROR ${String(e.message).split('\n')[0]}`], ellipsis: 0 } }
    if (SHOTS) await page.locator('#root').screenshot({ path: path.join(SHOTS, `${id}-${s}${long ? '-long' : ''}.png`) }).catch(() => {})
    if (process.env.EXPORT_PAIR) {
      const [raw, rel] = await page.evaluate(([w, h]) => window.__exportPair(w, h), SIZE[s])
      const same = raw === rel
      if (!same && SHOTS) { writeFileSync(path.join(SHOTS, `${id}-${s}${long ? '-long' : ''}-raw.png`), Buffer.from(raw.split(',')[1], 'base64')); writeFileSync(path.join(SHOTS, `${id}-${s}${long ? '-long' : ''}-rel.png`), Buffer.from(rel.split(',')[1], 'base64')) }
      if (!same) res.problems.push('EXPORT_PAIR the release changed the Chromium export')
    }
    if (SHOTS && process.env.EXPORT) {
      const url = await page.evaluate(([w, h]) => window.__export(w, h), SIZE[s]).catch((e) => console.log(`${tag}: export failed ${e.message}`))
      if (url) writeFileSync(path.join(SHOTS, `${id}-${s}${long ? '-long' : ''}-export.png`), Buffer.from(url.split(',')[1], 'base64'))
    }
    if (res.problems.length) { bad++; for (const p of res.problems) console.log(`${tag}: ${p}`) } else console.log(`${tag}: OK${res.ellipsis ? ` (${res.ellipsis} shortened with an ellipsis)` : ''}`)
  }
}
if (errors.length) { bad++; console.log(`page errors: ${errors.slice(0, 3).join(' | ')}`) }
await browser.close()
console.log(`\n${bad} render(s) with problems`)
process.exit(bad ? 1 : 0)
