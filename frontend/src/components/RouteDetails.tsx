import { LEVEL_COLORS } from '../lib/colors'
import { formatAt, formatDuration } from '../lib/format'
import type { Route } from '../types'

interface Props {
  route: Route
  onFocus: (lon: number, lat: number) => void
}

export default function RouteDetails({ route, onFocus }: Props) {
  const origin = route.checkpoints[0]
  return (
    <section className="card details">
      <h3>Route {route.id} checkpoints</h3>
      <p className="muted small">
        Driving {formatDuration(route.drive_s)}
        {route.stops.length > 0 && <> · {route.stops.length} HOS stop{route.stops.length > 1 ? 's' : ''} ({formatDuration(route.elapsed_s - route.drive_s)})</>}
        {' '}· weather at each point is the forecast for when the truck gets there.
      </p>
      {route.stops.length > 0 && (
        <ul className="stops">
          {route.stops.map((s) => (
            <li key={`${s.kind}-${s.start}`}>
              <span className={`stop-dot ${s.kind}`} />
              {s.kind === 'rest' ? '10h rest' : '30m break'} at mile {s.mile.toFixed(0)} · {formatAt(s.start, origin.utc_offset_s, origin.tz, true, origin.tz_name)}
            </li>
          ))}
        </ul>
      )}
      <div className="table-wrap">
        <table className="cps">
          <thead>
            <tr><th>Mile</th><th>ETA</th><th>Wind</th><th>Rain</th><th>Snow</th><th>Risk</th></tr>
          </thead>
          <tbody>
            {route.checkpoints.map((c) => (
              <tr key={c.mile} onClick={() => onFocus(c.lon, c.lat)} title={c.drivers.join(' · ') || 'Click to show on map'}>
                <td>{c.mile.toFixed(0)}</td>
                <td className="nowrap">{formatAt(c.eta, c.utc_offset_s, c.tz, false, c.tz_name)}</td>
                <td className="nowrap">{c.wind_mph.toFixed(0)}<small> mph</small></td>
                <td>{c.rain_in_hr.toFixed(2)}</td>
                <td>{c.snow_in_hr.toFixed(2)}</td>
                <td><span className="lvl" style={{ background: LEVEL_COLORS[c.level] }}>{c.level_name}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Rain and snow in inches per hour. Click a row to zoom to it.</p>
    </section>
  )
}
