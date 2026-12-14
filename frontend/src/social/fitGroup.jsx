// Shared sizes for fitted text. Each fitted piece of text finds its own largest
// size; pieces in the same named group (every grade on a fixtures list, every
// opposition name) then all draw at the smallest of those, so the rows of one
// post read as one set instead of each row at a different size.
//
// `LayerRoot` (postLayers.jsx) provides a group for every layout. Text with no
// group, or rendered outside a provider, keeps its own size.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

const FitGroupContext = createContext(null)

export function FitGroup({ children }) {
  const sizes = useRef(new Map()) // group -> Map(id -> size)
  const [mins, setMins] = useState({})
  const recompute = useCallback((group) => {
    const m = sizes.current.get(group)
    const min = m && m.size ? Math.min(...m.values()) : undefined
    setMins((cur) => (cur[group] === min ? cur : { ...cur, [group]: min }))
  }, [])
  const report = useCallback((group, id, size) => {
    if (!sizes.current.has(group)) sizes.current.set(group, new Map())
    const m = sizes.current.get(group)
    if (m.get(id) === size) return
    m.set(id, size)
    recompute(group)
  }, [recompute])
  const leave = useCallback((group, id) => {
    const m = sizes.current.get(group)
    if (m && m.delete(id)) recompute(group)
  }, [recompute])
  const value = useMemo(() => ({ report, leave, mins }), [report, leave, mins])
  return <FitGroupContext.Provider value={value}>{children}</FitGroupContext.Provider>
}

// For AutoFitText: report this text's own fitted size to its group and get the
// size the group draws at (undefined: no group, keep your own).
export function useFitGroup(group, id) {
  const ctx = useContext(FitGroupContext)
  const report = useCallback((size) => { if (ctx && group) ctx.report(group, id, size) }, [ctx, group, id])
  const leave = ctx?.leave
  useEffect(() => () => { if (leave && group) leave(group, id) }, [leave, group, id])
  return { report, cap: ctx && group ? ctx.mins[group] : undefined }
}
