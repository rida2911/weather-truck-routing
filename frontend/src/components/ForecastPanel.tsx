import { LEVEL_COLORS } from '../lib/colors'
import { formatAt } from '../lib/format'
import { METRIC_INFO } from '../lib/heat'
import type { Metric } from '../types'

interface Props {
  hour: number
  onHour: (h: number) => void
  playing: boolean
  onPlay: () => void
  metric: Metric
  onMetric: (m: Metric) => void
  showHeat: boolean
  onShowHeat: (v: boolean) => void
  baseTs: number
  tz: { offset: number; abbr: string; name?: string }
  departure: number
  status: 'loading' | 'error' | 'ready'
  error?: string | null
  onRetry: () => void
}

export default function ForecastPanel(p: Props) {
  const ts = p.baseTs + Math.round(p.hour * 4) * 900
  const sinceDep = (ts - p.departure) / 3600
  return (
    <div className="forecast" aria-label="Forecast time">
      <div className="fc-top">
        <button className="play" onClick={p.onPlay} aria-label={p.playing ? 'Pause' : 'Play forecast'} disabled={p.status !== 'ready'}>
          {p.playing ? '❚❚' : '▶'}
        </button>
        <div className="fc-time">
          <strong>{formatAt(ts, p.tz.offset, p.tz.abbr, true, p.tz.name)}</strong>
          <small>
            +{Math.floor(p.hour)}h forecast · {sinceDep < 0 ? 'before departure' : `${sinceDep.toFixed(1)}h after departure`}
          </small>
        </div>
        <div className="segmented small" role="radiogroup" aria-label="Heatmap layer">
          {(Object.keys(METRIC_INFO) as Metric[]).map((m) => (
            <button key={m} role="radio" aria-checked={p.metric === m} className={p.metric === m ? 'on' : ''} onClick={() => p.onMetric(m)}>
              {METRIC_INFO[m].label}
            </button>
          ))}
        </div>
        <label className="toggle small">
          <input type="checkbox" checked={p.showHeat} onChange={(e) => p.onShowHeat(e.target.checked)} />
          <span>Heatmap</span>
        </label>
      </div>
      <input
        className="slider"
        type="range"
        min={0}
        max={48}
        step={0.25}
        value={p.hour}
        onChange={(e) => p.onHour(Number(e.target.value))}
        aria-label="Forecast hour"
        disabled={p.status !== 'ready'}
      />
      <div className="fc-ticks" aria-hidden>
        {[0, 6, 12, 18, 24, 30, 36, 42, 48].map((h) => <span key={h}>{h}h</span>)}
      </div>
      <div className="fc-bottom">
        <div className="legend">
          {METRIC_INFO[p.metric].legend.map((l, i) => (
            <span key={l}><i style={{ background: LEVEL_COLORS[i] }} />{l}</span>
          ))}
        </div>
        {p.status === 'loading' && <span className="muted small"><span className="spinner small" /> Loading 48h corridor forecast…</span>}
        {p.status === 'error' && (
          <span className="error-text small">{p.error} <button className="link" onClick={p.onRetry}>Retry</button></span>
        )}
      </div>
    </div>
  )
}
