// How an event registration's people read on the admin screens.
//
// A registration taken since the form asked adults and kids separately carries
// both; an older one only has a total (`quantity`), and its mix is not guessed.
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

export function partyLabel(reg) {
  if (reg.adults != null || reg.kids != null) {
    const a = reg.adults || 0, k = reg.kids || 0
    return [a ? plural(a, 'adult', 'adults') : null, k ? plural(k, 'kid', 'kids') : null].filter(Boolean).join(', ')
  }
  return reg.quantity > 1 ? plural(reg.quantity, 'person', 'people') : ''
}

// The event's totals line from the server's `headcount` roll-up, or '' when
// there is nothing split to report.
export function headcountLabel(h) {
  if (!h || (!h.adults && !h.kids)) return ''
  const parts = [plural(h.adults, 'adult', 'adults'), plural(h.kids, 'kid', 'kids')]
  if (h.not_split) parts.push(`${h.not_split} not split (registered before the form asked)`)
  return parts.join(' · ')
}
