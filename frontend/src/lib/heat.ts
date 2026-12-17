import type { Feature, LineString } from 'geojson'
import type { HeatResponse, Metric, Route } from '../types'

/** Same band edges as the backend risk rules. */
const EDGES: Record<Exclude<Metric, 'risk'>, [number, number, number, number]> = {
  wind: [25, 35, 45, 55],
  rain: [0.1, 0.25, 0.5, 1.0],
  snow: [0.5, 1.0, 2.0, 3.0],
}

export const METRIC_INFO: Record<Metric, { label: string; legend: string[] }> = {
  risk: { label: 'Risk', legend: ['Low', 'Moderate', 'High', 'Severe', 'No Travel'] },
  wind: { label: 'Wind', legend: ['<25', '25', '35', '45', '55+ mph'] },
  rain: { label: 'Rain', legend: ['<0.1', '0.1', '0.25', '0.5', '1+ in/hr'] },
  snow: { label: 'Snow', legend: ['<0.5', '0.5', '1', '2', '3+ in/hr'] },
}

/** Map a raw value onto the same 0..4 scale as the risk index (band = integer part). */
function bandIndex(value: number, edges: [number, number, number, number]): number {
  let lo = 0
  for (let i = 0; i < edges.length; i++) {
    if (value < edges[i]) return i + ((value - lo) / (edges[i] - lo)) * 0.999
    lo = edges[i]
  }
  return 4
}

/** Heatmap weight 0..1 for each point at a fractional hour (linear blend between hours). */
export function weightsAt(heat: HeatResponse, metric: Metric, hour: number, out: Float32Array): Float32Array {
  const rows = heat[metric]
  const maxH = rows.length - 1
  const h = Math.min(Math.max(hour, 0), maxH)
  const i0 = Math.floor(h)
  const i1 = Math.min(i0 + 1, maxH)
  const t = h - i0
  const a = rows[i0]
  const b = rows[i1]
  for (let p = 0; p < out.length; p++) {
    const v = (a[p] ?? 0) * (1 - t) + (b[p] ?? 0) * t
    const idx = metric === 'risk' ? v : bandIndex(v, EDGES[metric])
    out[p] = Math.min(Math.max(idx / 4, 0), 1)
  }
  return out
}

/** Truck position on a route at a clock time (seconds after departure). */
export function positionAt(route: Route, secondsAfterDeparture: number): [number, number] {
  const tl = route.timeline
  if (secondsAfterDeparture <= tl[0][0]) return [tl[0][1], tl[0][2]]
  const last = tl[tl.length - 1]
  if (secondsAfterDeparture >= last[0]) return [last[1], last[2]]
  let lo = 0
  let hi = tl.length - 1
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (tl[mid][0] <= secondsAfterDeparture) lo = mid
    else hi = mid
  }
  const [t0, x0, y0] = tl[lo]
  const [t1, x1, y1] = tl[hi]
  const f = t1 === t0 ? 0 : (secondsAfterDeparture - t0) / (t1 - t0)
  return [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f]
}

/** Split a route line into pieces coloured by the risk level of the checkpoint covering them. */
export function riskSegments(route: Route): Feature<LineString>[] {
  const geom = route.geometry
  const R = 3958.8
  const toRad = Math.PI / 180
  const cum = [0]
  for (let i = 1; i < geom.length; i++) {
    const [lon1, lat1] = geom[i - 1]
    const [lon2, lat2] = geom[i]
    const dLat = (lat2 - lat1) * toRad
    const dLon = (lon2 - lon1) * toRad
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.sin(dLon / 2) ** 2
    cum.push(cum[i - 1] + 2 * R * Math.asin(Math.min(1, Math.sqrt(h))))
  }
  // Rescale: the simplified geometry is slightly shorter than the true route length.
  const scale = cum[cum.length - 1] > 0 ? route.distance_mi / cum[cum.length - 1] : 1
  const pointAt = (mile: number): [number, number] => {
    const target = mile / scale
    let i = 1
    while (i < cum.length - 1 && cum[i] < target) i++
    const span = cum[i] - cum[i - 1] || 1
    const f = Math.min(Math.max((target - cum[i - 1]) / span, 0), 1)
    return [geom[i - 1][0] + (geom[i][0] - geom[i - 1][0]) * f, geom[i - 1][1] + (geom[i][1] - geom[i - 1][1]) * f]
  }

  const cps = route.checkpoints
  const features: Feature<LineString>[] = []
  for (let k = 0; k < cps.length; k++) {
    const start = k === 0 ? 0 : (cps[k - 1].mile + cps[k].mile) / 2
    const end = k === cps.length - 1 ? route.distance_mi : (cps[k].mile + cps[k + 1].mile) / 2
    if (end <= start) continue
    const coords: [number, number][] = [pointAt(start)]
    for (let i = 0; i < geom.length; i++) {
      const m = cum[i] * scale
      if (m > start && m < end) coords.push(geom[i])
    }
    coords.push(pointAt(end))
    features.push({
      type: 'Feature',
      properties: { level: cps[k].level },
      geometry: { type: 'LineString', coordinates: coords },
    })
  }
  return features
}
