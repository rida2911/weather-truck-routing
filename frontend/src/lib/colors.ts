export const LEVEL_NAMES = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']
export const LEVEL_COLORS = ['#22c55e', '#eab308', '#f97316', '#dc2626', '#7e22ce']
export const ROUTE_COLORS: Record<string, string> = { A: '#2563eb', B: '#0d9488', C: '#64748b' }

export const routeColor = (id: string) => ROUTE_COLORS[id] ?? '#334155'
