// The browser half of the one-request whiteboard: `expandBoard` (src/pages/admin/betterselect/selectionBoard.js)
// must give back exactly what `GET /selection/{id}` returns, for the real server responses recorded by
// backend/verification/verify_whiteboard_board.py check --out DIR.
//
//   DUMPS=/path/to/dir node verification/verify_selection_board_helper.mjs
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { isDeepStrictEqual } from 'node:util'

const here = path.dirname(fileURLToPath(import.meta.url))
const { expandBoard } = await import(pathToFileURL(path.join(here, '../src/pages/admin/betterselect/selectionBoard.js')).href)
const dir = process.env.DUMPS
const read = (n) => JSON.parse(fs.readFileSync(path.join(dir, n), 'utf8'))

let pass = 0, fail = 0
const check = (label, ok) => { if (ok) { pass++; console.log('  ok  ', label) } else { fail++; console.log('  FAIL', label) } }

for (const mode of ['full', 'trim']) {
  const singles = read(`singles_${mode}.json`)
  const board = read(`board_${mode}.json`)
  const keep = JSON.stringify(board)            // expandBoard must not touch what it is given
  const list = expandBoard(board)
  check(`${mode}: one answer per team, in the order asked`, list.length === Object.keys(singles).length && list.every((d, i) => d.fixture.id === board.fixtures[i].fixture.id))
  for (const d of list) {
    const want = singles[d.fixture.id]
    check(`${mode}: ${d.fixture.opponent_name || d.fixture.id} is deep-equal to its own answer (${d.pool.length} players)`, isDeepStrictEqual(d, want))
    check(`${mode}: ${d.fixture.opponent_name || d.fixture.id} pool order matches`, JSON.stringify(d.pool.map((p) => p.id)) === JSON.stringify(want.pool.map((p) => p.id)))
  }
  check(`${mode}: the board input was not changed`, JSON.stringify(board) === keep)
  // a player's record in one team is a copy: changing it leaves the others alone
  const id = list[0].pool[0].id
  const others = list.slice(1).filter((d) => d.pool.some((p) => p.id === id))
  const before = others.map((d) => JSON.stringify(d.pool.find((p) => p.id === id)))
  list[0].pool[0].__touched = true
  check(`${mode}: records are copies per team`, others.length > 0 && others.every((d, i) => JSON.stringify(d.pool.find((p) => p.id === id)) === before[i]))
}
// a player who differs between teams really was exercised
const board = read('board_full.json')
const diffs = board.fixtures.flatMap((f) => Object.values(f.pool_diff))
check('some players differ between teams', diffs.length > 0)
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
