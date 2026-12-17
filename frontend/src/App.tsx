import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { fetchHeatmap, planTrip } from './api'
import ForecastPanel from './components/ForecastPanel'
import MapView from './components/MapView'
import RouteCards from './components/RouteCards'
import RouteDetails from './components/RouteDetails'
import TripForm from './components/TripForm'
import type { HeatResponse, Metric, PlanRequest, PlanResponse } from './types'

const PLAY_HOURS_PER_SECOND = 3

export default function App() {
  const [plan, setPlan] = useState<PlanResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [stage, setStage] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [heat, setHeat] = useState<HeatResponse | null>(null)
  const [heatStatus, setHeatStatus] = useState<'loading' | 'error' | 'ready'>('ready')
  const [heatError, setHeatError] = useState<string | null>(null)
  const [hour, setHour] = useState(0)
  const [metric, setMetric] = useState<Metric>('risk')
  const [showHeat, setShowHeat] = useState(true)
  const [playing, setPlaying] = useState(false)
  const [focus, setFocus] = useState<{ lon: number; lat: number; key: number } | null>(null)
  const lastReq = useRef<PlanRequest | null>(null)
  const seq = useRef(0)

  const loadHeat = useCallback(async (p: PlanResponse, req: PlanRequest, id: number) => {
    setHeatStatus('loading')
    setHeatError(null)
    try {
      const h = await fetchHeatmap(p, req.departure, req.load_lbs)
      if (id !== seq.current) return
      setHeat(h)
      setHeatStatus('ready')
    } catch (e) {
      if (id !== seq.current) return
      setHeatStatus('error')
      setHeatError((e as Error).message)
    }
  }, [])

  const submit = async (req: PlanRequest) => {
    const id = ++seq.current
    lastReq.current = req
    setLoading(true)
    setError(null)
    setPlaying(false)
    try {
      const p = await planTrip(req, (msg) => id === seq.current && setStage(msg))
      if (id !== seq.current) return
      setPlan(p)
      setHeat(null)
      setSelectedId(p.recommended_id)
      const base = Math.floor(p.meta.departure / 3600) * 3600
      setHour(Math.round(((p.meta.departure - base) / 3600) * 4) / 4)
      void loadHeat(p, req, id)
    } catch (e) {
      if (id === seq.current) setError((e as Error).message)
    } finally {
      if (id === seq.current) setLoading(false)
    }
  }

  // Forecast playback
  useEffect(() => {
    if (!playing) return
    let raf = 0
    let last = performance.now()
    const tick = (now: number) => {
      const dt = (now - last) / 1000
      last = now
      setHour((h) => {
        const next = h + dt * PLAY_HOURS_PER_SECOND
        if (next >= 48) {
          setPlaying(false)
          return 48
        }
        return next
      })
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing])

  const selected = useMemo(() => plan?.routes.find((r) => r.id === selectedId) ?? null, [plan, selectedId])
  const recommended = plan?.routes.find((r) => r.id === plan.recommended_id)
  const originCp = (selected ?? plan?.routes[0])?.checkpoints[0]

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <img src="/favicon.svg" alt="" width={34} height={34} />
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Safest route by weather, load and travel time</p>
          </div>
        </header>

        <TripForm loading={loading} onSubmit={submit} />
        {error && <div className="card alert" role="alert">{error}</div>}

        {plan && recommended && (
          <>
            {plan.meta.mock && (
              <div className="card demo">Demo mode: routes and weather are synthetic (PROVIDERS=mock).</div>
            )}
            <section className={`card recommend ${recommended.risk_miles['No Travel'] > 0 ? 'danger' : ''}`}>
              <div className="eyebrow">Recommended</div>
              <h2>Route {recommended.id} {recommended.summary && <span className="muted">via {recommended.summary}</span>}</h2>
              <p>{plan.recommendation}</p>
              {plan.notes.map((n) => <p key={n} className="note">{n}</p>)}
            </section>
            <RouteCards routes={plan.routes} selectedId={selectedId} onSelect={setSelectedId} />
            {selected && <RouteDetails route={selected} onFocus={(lon, lat) => setFocus({ lon, lat, key: Date.now() })} />}
          </>
        )}

        {!plan && !loading && (
          <section className="card how">
            <h3>How it works</h3>
            <ol>
              <li>Three route options come from a routing API (OSRM).</li>
              <li>Each route is sampled every 10, 25 or 50 miles. The truck's arrival time at each point includes truck speed limits and optional driver rest breaks.</li>
              <li>The hourly forecast for that place and time is scored with the wind, rain, snow and load rules.</li>
              <li>Routes are ranked by No Travel miles, then Severe miles, High miles, average risk and travel time.</li>
            </ol>
          </section>
        )}
        <footer className="credits">
          Routing © OSRM / OpenStreetMap · Weather © Open-Meteo · Places © Photon · Map © CARTO
        </footer>
      </aside>

      <main className="mapwrap">
        <MapView
          plan={plan}
          selectedId={selectedId}
          onSelect={setSelectedId}
          heat={heat}
          hour={hour}
          metric={metric}
          showHeat={showHeat}
          focus={focus}
        />
        {loading && (
          <div className="map-loading" role="status"><span className="spinner" /> {stage || 'Planning…'}</div>
        )}
        {plan && originCp && (
          <ForecastPanel
            hour={hour}
            onHour={(h) => { setPlaying(false); setHour(h) }}
            playing={playing}
            onPlay={() => { if (hour >= 48) setHour(0); setPlaying((p) => !p) }}
            metric={metric}
            onMetric={setMetric}
            showHeat={showHeat}
            onShowHeat={setShowHeat}
            baseTs={heat?.hours[0] ?? Math.floor(plan.meta.departure / 3600) * 3600}
            tz={{ offset: originCp.utc_offset_s, abbr: originCp.tz, name: originCp.tz_name }}
            departure={plan.meta.departure}
            status={heatStatus}
            error={heatError}
            onRetry={() => lastReq.current && void loadHeat(plan, lastReq.current, seq.current)}
          />
        )}
      </main>
    </div>
  )
}
