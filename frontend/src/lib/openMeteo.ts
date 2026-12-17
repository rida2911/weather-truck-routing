import type { LonLat } from '../types'

/**
 * Fetches hourly forecasts from Open-Meteo in the browser, with the same parameters the
 * Django backend uses. The raw responses are posted to the backend, which does all the
 * unit conversion, interpolation and risk scoring. Fetching here uses the visitor's own
 * free-tier quota instead of the (shared) server IP.
 */
const URL_BASE = import.meta.env.VITE_OPEN_METEO_URL ?? 'https://api.open-meteo.com/v1/forecast'
const HOURLY = 'wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m'
const BATCH = 50
const PARALLEL = 3

export interface FetchParams {
  points: LonLat[]
  past_days: number
  forecast_days: number
}

async function fetchBatch(points: LonLat[], pastDays: number, forecastDays: number): Promise<unknown[]> {
  const params = new URLSearchParams({
    latitude: points.map((p) => p[1].toFixed(4)).join(','),
    longitude: points.map((p) => p[0].toFixed(4)).join(','),
    hourly: HOURLY,
    wind_speed_unit: 'mph',
    temperature_unit: 'fahrenheit',
    timezone: 'auto',
    timeformat: 'unixtime',
    past_days: String(pastDays),
    forecast_days: String(forecastDays),
  })
  for (let attempt = 0; ; attempt++) {
    const res = await fetch(`${URL_BASE}?${params}`)
    if (res.ok) {
      const data = await res.json()
      return Array.isArray(data) ? data : [data]
    }
    if (res.status === 429 && attempt < 2) {
      await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)))
      continue
    }
    const body = await res.json().catch(() => null)
    throw new Error(`Weather service problem: ${body?.reason ?? `HTTP ${res.status}`}`)
  }
}

export async function fetchForecasts({ points, past_days, forecast_days }: FetchParams): Promise<unknown[]> {
  const batches: LonLat[][] = []
  for (let i = 0; i < points.length; i += BATCH) batches.push(points.slice(i, i + BATCH))
  const results: unknown[][] = new Array(batches.length)
  let next = 0
  const worker = async () => {
    while (next < batches.length) {
      const i = next++
      results[i] = await fetchBatch(batches[i], past_days, forecast_days)
    }
  }
  await Promise.all(Array.from({ length: Math.min(PARALLEL, batches.length) }, worker))
  return results.flat()
}
