// `GET /selection/board` sends each player's record once and, per team, only what differs for that team.
// This puts it back into the shape `GET /selection/{id}` returns, one answer per team in the order asked,
// so the board code reads exactly what it always read. Every record is a fresh copy: a team's pool can
// be edited without touching another team's.
export function expandBoard(board) {
  const players = board?.players || {}
  return (board?.fixtures || []).map((fx) => {
    const { pool_order: order = [], pool_diff: diffs = {}, ...rest } = fx
    const pool = order.map((id) => {
      const rec = { ...players[id] }
      const diff = diffs[id]
      if (diff) {
        const { _drop: drop, ...changed } = diff
        Object.assign(rec, changed)
        if (drop) drop.forEach((k) => { delete rec[k] })
      }
      return rec
    })
    return { ...rest, pool }
  })
}
