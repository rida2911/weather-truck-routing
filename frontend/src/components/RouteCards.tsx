import { LEVEL_COLORS, LEVEL_NAMES, routeColor } from '../lib/colors'
import { formatAt, formatDuration, miles } from '../lib/format'
import type { Route } from '../types'

export function RiskBar({ route }: { route: Route }) {
  return (
    <div className="riskbar" aria-label="Miles by risk level">
      {LEVEL_NAMES.map((name, i) => {
        const v = route.risk_miles[name] ?? 0
        if (v <= 0) return null
        return (
          <span
            key={name}
            style={{ width: `${(v / route.distance_mi) * 100}%`, background: LEVEL_COLORS[i] }}
            title={`${name}: ${v.toFixed(0)} mi`}
          />
        )
      })}
    </div>
  )
}

interface Props {
  routes: Route[]
  selectedId: string | null
  onSelect: (id: string) => void
}

export default function RouteCards({ routes, selectedId, onSelect }: Props) {
  const fastest = Math.min(...routes.map((r) => r.elapsed_s))
  return (
    <div className="routes" role="list">
      {[...routes].sort((a, b) => a.rank - b.rank).map((r) => {
        const last = r.checkpoints[r.checkpoints.length - 1]
        const extra = r.elapsed_s - fastest
        return (
          <button
            key={r.id}
            role="listitem"
            className={`route-card ${r.id === selectedId ? 'selected' : ''}`}
            style={{ ['--route' as string]: routeColor(r.id) }}
            onClick={() => onSelect(r.id)}
            aria-pressed={r.id === selectedId}
          >
            <div className="rc-head">
              <span className="rc-dot" />
              <strong>Route {r.id}</strong>
              {r.recommended && <span className="badge rec">Recommended</span>}
              <span className="badge" style={{ background: LEVEL_COLORS[r.max_level] }}>Max {r.max_level_name}</span>
            </div>
            {r.summary && <div className="rc-via" title={r.summary}>via {r.summary}</div>}
            <div className="rc-stats">
              <div><b>{formatDuration(r.elapsed_s)}</b><small>{extra > 60 ? `+${formatDuration(extra)}` : 'fastest'}</small></div>
              <div><b>{miles(r.distance_mi)}</b><small>distance</small></div>
              <div><b>{last ? formatAt(r.arrival, last.utc_offset_s, last.tz, true, last.tz_name).replace(/^\w+ /, '') : '–'}</b><small>arrival</small></div>
            </div>
            <RiskBar route={r} />
            <div className="rc-risk">
              <span className={r.risk_miles['No Travel'] > 0 ? 'warn' : ''}>No Travel {r.risk_miles['No Travel'].toFixed(0)} mi</span>
              <span>Severe {r.risk_miles.Severe.toFixed(0)} mi</span>
              <span>High {r.risk_miles.High.toFixed(0)} mi</span>
              <span>Avg risk {r.avg_risk.toFixed(2)}</span>
            </div>
          </button>
        )
      })}
    </div>
  )
}
