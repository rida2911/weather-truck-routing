import { type FetchParams, fetchForecasts } from './lib/openMeteo'
import type { HeatResponse, Place, PlanRequest, PlanResponse } from './types'

const BASE = import.meta.env.VITE_API_BASE ?? ''

export class ApiError extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, init)
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.')
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 400 && data?.fields) {
      const first = Object.entries(data.fields as Record<string, unknown>)[0]
      const msg = Array.isArray(first?.[1]) ? String(first[1][0]) : JSON.stringify(first?.[1])
      throw new ApiError(`${first?.[0]}: ${msg}`)
    }
    if (res.status === 429) throw new ApiError('Too many requests. Please wait a minute and try again.')
    throw new ApiError(data?.error ?? `Request failed (${res.status})`)
  }
  return data as T
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export function geocode(q: string, signal?: AbortSignal): Promise<Place[]> {
  return call<{ results: Place[] }>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal }).then((r) => r.results)
}

export interface Prepared {
  plan_id: string
  weather_source: 'server' | 'client'
  weather_fetch: FetchParams
}

/** Step 1: routes, checkpoints and ETAs; tells us which forecasts are needed. */
export function preparePlan(req: PlanRequest): Promise<Prepared> {
  return call<Prepared>('/api/plan/prepare', json(req))
}

/** Step 2: score with forecasts fetched in the browser (or let the server fetch them). */
export function scorePlan(plan_id: string, forecasts?: unknown[]): Promise<PlanResponse> {
  return call<PlanResponse>('/api/plan/score', json(forecasts ? { plan_id, forecasts } : { plan_id }))
}

export async function planTrip(req: PlanRequest, onStage?: (stage: string) => void): Promise<PlanResponse> {
  onStage?.('Finding 3 routes and truck ETAs…')
  const prep = await preparePlan(req)
  if (prep.weather_source === 'client') {
    onStage?.(`Getting the forecast for ${prep.weather_fetch.points.length} points along the routes…`)
    const forecasts = await fetchForecasts(prep.weather_fetch)
    onStage?.('Scoring weather risk and ranking routes…')
    return scorePlan(prep.plan_id, forecasts)
  }
  onStage?.('Checking the forecast and ranking routes…')
  return scorePlan(prep.plan_id)
}

export async function fetchHeatmap(plan: PlanResponse, departure: string, load_lbs: number): Promise<HeatResponse> {
  const points = plan.heatmap_grid.points
  const body: Record<string, unknown> = { points, departure, load_lbs }
  if (plan.meta.weather_source === 'client') {
    body.forecasts = await fetchForecasts({ points, ...plan.meta.heatmap_fetch })
  }
  return call<HeatResponse>('/api/heatmap', json(body))
}
