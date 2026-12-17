import type { HeatResponse, LonLat, Place, PlanRequest, PlanResponse } from './types'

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

export function planTrip(req: PlanRequest): Promise<PlanResponse> {
  return call<PlanResponse>('/api/plan', json(req))
}

export function fetchHeatmap(points: LonLat[], departure: string, load_lbs: number): Promise<HeatResponse> {
  return call<HeatResponse>('/api/heatmap', json({ points, departure, load_lbs }))
}
