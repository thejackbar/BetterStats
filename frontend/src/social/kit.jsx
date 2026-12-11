// The BetterPosts element kit: the small pieces every layout draws (a name on
// one line, a label over at most two, a ground under a time), built once. A
// layout passes its own font, colour and design size; how the text fits is
// decided here, so a change to the rule reaches every layout that uses it.
//
// The rule: text shrinks before it is cut. A line keeps its design size while
// it fits, steps down to `min` (default 70% of the size) when it does not, and
// only past that is it shortened with an ellipsis. A label may wrap to `lines`
// lines and shrinks until it does; it never runs to a third line.
import { Children, isValidElement } from 'react'
import { AutoFitText } from './cricket-templates'

// The words inside children, nested elements included, so a change to what the
// line says re-fits it (AutoFitText only re-measures on its own deps).
function wordsOf(node) {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(wordsOf).join('')
  if (isValidElement(node)) {
    const p = node.props || {}
    return wordsOf(p.children) + (p.past ? JSON.stringify(p.past) : '') + (p.text ? String(p.text) : '')
  }
  return Children.toArray(node).map(wordsOf).join('')
}

const FLOOR = 0.7
// Small print never goes below this, whatever its design size: a ground or a
// HOME/AWAY word under 10px cannot be read on a phone. Past it, the ellipsis.
const SMALL_FLOOR = 10
const floorFor = (size, share) => Math.min(size, Math.max(SMALL_FLOOR, Math.round(size * share)))

// `group` names the set this text shares one size with on the post (every
// "grade", every "opp"): all draw at the size the tightest of them needs. The
// design size is part of the key, so a feature row and a small list on the same
// post that both print grades are two sets, not one.
const groupKey = (group, size, lines) => (group ? `${group}@${size}x${lines}` : undefined)

// One line: an opposition, a player, a ground. `size` is the design size.
export function FitLine({ size, min, group, children, text, style = {}, measureDeps = [], ...rest }) {
  const floor = min != null ? min : floorFor(size, FLOOR)
  return (
    <AutoFitText
      max={size} min={floor} lines={1} pad={2} group={groupKey(group, size, 1)}
      text={text} measureDeps={[wordsOf(children), ...measureDeps]}
      style={{ textOverflow: 'ellipsis', minWidth: 0, ...style }}
      {...rest}
    >
      {children}
    </AutoFitText>
  )
}

// Up to `lines` lines (default two): a grade, a headline in a column.
export function FitLines({ size, min, lines = 2, group, children, text, style = {}, measureDeps = [], ...rest }) {
  const floor = min != null ? min : floorFor(size, 0.62)
  return (
    <AutoFitText
      max={size} min={floor} lines={lines} group={groupKey(group, size, lines)} lineSlack={0.45}
      text={text} measureDeps={[wordsOf(children), ...measureDeps]}
      style={{ minWidth: 0, ...style }}
      {...rest}
    >
      {children}
    </AutoFitText>
  )
}
