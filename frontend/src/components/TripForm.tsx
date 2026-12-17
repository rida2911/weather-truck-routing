import { useState } from 'react'
import { localInputValue, nextHour } from '../lib/format'
import type { Place, PlanRequest } from '../types'
import PlaceInput from './PlaceInput'

const EXAMPLE: { origin: Place; destination: Place } = {
  origin: { label: 'Dallas, Texas, US', lat: 32.7767, lon: -96.797 },
  destination: { label: 'Chicago, Illinois, US', lat: 41.8781, lon: -87.6298 },
}
const LOAD_PRESETS = [20_000, 35_000, 45_000]

interface Props {
  loading: boolean
  onSubmit: (req: PlanRequest) => void
}

export default function TripForm({ loading, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(null)
  const [destination, setDestination] = useState<Place | null>(null)
  const [departure, setDeparture] = useState(localInputValue(nextHour()))
  const [load, setLoad] = useState('36000')
  const [interval, setInterval] = useState<10 | 25 | 50>(25)
  const [hos, setHos] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const dep = new Date(departure)
    const weight = Number(load)
    if (!origin || !destination) return setError('Pick the origin and destination from the suggestions.')
    if (Number.isNaN(dep.getTime())) return setError('Enter a valid departure date and time.')
    if (dep.getTime() < Date.now() - 2 * 3600_000) return setError('Departure cannot be in the past.')
    if (dep.getTime() > Date.now() + 7 * 86400_000) return setError('Departure must be within the next 7 days.')
    if (!Number.isFinite(weight) || weight <= 0 || weight > 120_000) return setError('Load weight must be between 1 and 120,000 lb.')
    setError(null)
    onSubmit({ origin, destination, departure: dep.toISOString(), load_lbs: weight, interval_mi: interval, hos })
  }

  return (
    <form className="card form" onSubmit={submit} noValidate>
      <div className="form-head">
        <h2>Plan a trip</h2>
        <button type="button" className="link" onClick={() => { setOrigin(EXAMPLE.origin); setDestination(EXAMPLE.destination) }}>
          Try Dallas → Chicago
        </button>
      </div>
      <PlaceInput label="Origin" value={origin} onChange={setOrigin} placeholder="City or address" />
      <div className="swap-row">
        <button
          type="button"
          className="swap"
          aria-label="Swap origin and destination"
          title="Swap origin and destination"
          onClick={() => { const o = origin; setOrigin(destination); setDestination(o) }}
        >
          ⇅ Swap
        </button>
      </div>
      <PlaceInput label="Destination" value={destination} onChange={setDestination} placeholder="City or address" />

      <div className="row">
        <label className="field">
          <span>Departure</span>
          <input type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} />
        </label>
        <label className="field">
          <span>Load weight</span>
          <div className="suffix">
            <input type="number" inputMode="numeric" min={1} max={120000} step={500} value={load} onChange={(e) => setLoad(e.target.value)} />
            <em>lb</em>
          </div>
        </label>
      </div>
      <div className="chips" aria-label="Load presets">
        {LOAD_PRESETS.map((w) => (
          <button key={w} type="button" className={Number(load) === w ? 'chip on' : 'chip'} onClick={() => setLoad(String(w))}>
            {(w / 1000).toFixed(0)}k lb
          </button>
        ))}
      </div>

      <div className="row align-end">
        <div className="field">
          <span>Weather sample every</span>
          <div className="segmented" role="radiogroup" aria-label="Checkpoint interval">
            {([10, 25, 50] as const).map((v) => (
              <button key={v} type="button" role="radio" aria-checked={interval === v} className={interval === v ? 'on' : ''} onClick={() => setInterval(v)}>
                {v} mi
              </button>
            ))}
          </div>
        </div>
        <label className="toggle" title="30-min break after 8h driving, 10h rest after 11h driving">
          <input type="checkbox" checked={hos} onChange={(e) => setHos(e.target.checked)} />
          <span>Driver HOS breaks</span>
        </label>
      </div>

      {error && <p className="error-text">{error}</p>}
      <button className="primary" type="submit" disabled={loading}>
        {loading ? <><span className="spinner small light" /> Planning routes…</> : 'Find safest route'}
      </button>
    </form>
  )
}
