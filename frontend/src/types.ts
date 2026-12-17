export type LonLat = [number, number]

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface Checkpoint {
  mile: number
  lon: number
  lat: number
  eta: number
  utc_offset_s: number
  tz: string
  /** IANA zone (e.g. America/Chicago) for proper abbreviations like CST/CDT */
  tz_name: string
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
  temp_f: number
  level: number
  level_name: string
  index: number
  drivers: string[]
  covers_mi: number
}

export interface Stop {
  kind: 'break' | 'rest'
  start: number
  duration_s: number
  mile: number
  lon: number
  lat: number
}

export interface Route {
  id: string
  summary: string
  source: string
  distance_mi: number
  drive_s: number
  elapsed_s: number
  arrival: number
  geometry: LonLat[]
  checkpoints: Checkpoint[]
  stops: Stop[]
  /** [seconds after departure, lon, lat] */
  timeline: [number, number, number][]
  risk_miles: Record<string, number>
  avg_risk: number
  max_level: number
  max_level_name: string
  rank: number
  recommended: boolean
}

export interface PlanResponse {
  routes: Route[]
  recommended_id: string
  recommendation: string
  heatmap_grid: { points: LonLat[]; spacing_mi: number }
  notes: string[]
  meta: {
    departure: number
    load_lbs: number
    interval_mi: number
    hos: boolean
    mock: boolean
    level_names: string[]
    weather_source: 'server' | 'client'
    heatmap_fetch: { past_days: number; forecast_days: number }
  }
}

export type Metric = 'risk' | 'wind' | 'rain' | 'snow'

export interface HeatResponse {
  hours: number[]
  points: LonLat[]
  risk: (number | null)[][]
  wind: (number | null)[][]
  rain: (number | null)[][]
  snow: (number | null)[][]
}

export interface PlanRequest {
  origin: Place
  destination: Place
  departure: string
  load_lbs: number
  interval_mi: 10 | 25 | 50
  hos: boolean
}
