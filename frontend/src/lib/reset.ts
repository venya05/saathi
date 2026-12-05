// Bumped after a successful "Reset demo": ConsoleLayout keys the page on it, so SOPs / approvals / settings refetch.
let generation = 0
const subs = new Set<() => void>()
export const resetGeneration = () => generation
export function subscribeReset(f: () => void) { subs.add(f); return () => { subs.delete(f) } }
export function bumpReset() { generation += 1; subs.forEach((f) => f()) }
