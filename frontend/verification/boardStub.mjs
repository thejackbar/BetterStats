// For the older whiteboard scripts, whose stubs answer `GET /selection/{id}` only. The whiteboard now asks
// `GET /selection/board?ids=a,b` for a day; this answers it from each script's own per-team stub (fetched
// inside the page, so it goes through the same routes) and sends it the way the server does: each player's
// record once, then per team only what differs. Call it after the script's other routes are set up.
// The encoding is proved against the real server in backend/verification/verify_whiteboard_board.py and
// verify_whiteboard_board_browser.mjs; here it only has to carry the script's fake data.
export function encodeBoard(singles) {
  const players = {}
  const fixtures = singles.map((sel) => {
    const { pool = [], ...rest } = sel
    const order = []
    const diffs = {}
    for (const rec of pool) {
      order.push(rec.id)
      const base = players[rec.id]
      if (!base) { players[rec.id] = rec; continue }
      const diff = {}
      for (const k of Object.keys(rec)) if (!(k in base) || JSON.stringify(base[k]) !== JSON.stringify(rec[k])) diff[k] = rec[k]
      const gone = Object.keys(base).filter((k) => !(k in rec))
      if (gone.length) diff._drop = gone
      if (Object.keys(diff).length) diffs[rec.id] = diff
    }
    return { ...rest, pool_order: order, pool_diff: diffs }
  })
  return { fixtures, players }
}

export async function stubBoard(page) {
  await page.route(/\/api\/selection\/board(\?.*)?$/, async (r) => {
    const u = new URL(r.request().url())
    const ids = (u.searchParams.get('ids') || '').split(',').filter(Boolean)
    const trim = u.searchParams.get('trim_old') === 'true'
    try {
      const singles = await page.evaluate(
        ({ ids: list, trim: t }) => Promise.all(list.map((id) => fetch(`/api/selection/${id}${t ? '?trim_old=true' : ''}`).then((x) => x.json()))),
        { ids, trim },
      )
      await r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(encodeBoard(singles)) })
    } catch { /* the script closed the browser with this request in flight */ }
  })
}
