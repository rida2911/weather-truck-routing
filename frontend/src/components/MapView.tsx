import type { ExpressionSpecification, StyleSpecification } from '@maplibre/maplibre-gl-style-spec'
import { type GeoJSONSource, LngLatBounds, Map as MLMap, Marker, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Feature, FeatureCollection, LineString, Point } from 'geojson'
import { useEffect, useMemo, useRef, useState } from 'react'
import { LEVEL_COLORS, routeColor } from '../lib/colors'
import { formatAt } from '../lib/format'
import { positionAt, riskSegments, weightsAt } from '../lib/heat'
import type { HeatResponse, Metric, PlanResponse } from '../types'

// The worker ships as a separate file; point MapLibre at the copy Vite emits.
setWorkerUrl(workerUrl)

const BLANK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#e9eef2' } }],
}

function mapStyle(): string | StyleSpecification {
  if (new URLSearchParams(window.location.search).get('basemap') === 'none') return BLANK_STYLE
  return import.meta.env.VITE_MAP_STYLE || 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'
}

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }

const LEVEL_MATCH = [
  'match', ['get', 'level'],
  0, LEVEL_COLORS[0], 1, LEVEL_COLORS[1], 2, LEVEL_COLORS[2], 3, LEVEL_COLORS[3], LEVEL_COLORS[4],
] as unknown as ExpressionSpecification

const HEAT_RAMP = [
  'interpolate', ['linear'], ['heatmap-density'],
  0, 'rgba(34,197,94,0)',
  0.06, 'rgba(34,197,94,0.22)',
  0.24, 'rgba(34,197,94,0.42)',
  0.25, 'rgba(234,179,8,0.5)',
  0.5, 'rgba(249,115,22,0.6)',
  0.75, 'rgba(220,38,38,0.66)',
  1, 'rgba(126,34,206,0.72)',
] as unknown as ExpressionSpecification

/** Kernel radius = 1.5 × grid spacing, so neighbouring kernels overlap into a smooth field. */
const RADIUS_TO_SPACING = 1.5
// Sum of overlapping Gaussian kernels on a square grid ≈ 0.2785·(R/S)²·intensity; normalise to 1.
const HEAT_INTENSITY = 1 / (0.2785 * RADIUS_TO_SPACING * RADIUS_TO_SPACING)

function heatRadius(spacingMi: number, lat: number): ExpressionSpecification {
  // MapLibre's world is 512 px wide at zoom 0.
  const metresPerPxZ0 = 78271.517 * Math.cos((lat * Math.PI) / 180)
  const r0 = (RADIUS_TO_SPACING * spacingMi * 1609.344) / metresPerPxZ0
  return ['interpolate', ['exponential', 2], ['zoom'], 0, r0, 16, r0 * 2 ** 16]
}

function esc(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
}

interface Props {
  plan: PlanResponse | null
  selectedId: string | null
  onSelect: (id: string) => void
  heat: HeatResponse | null
  hour: number
  metric: Metric
  showHeat: boolean
  focus: { lon: number; lat: number; key: number } | null
}

export default function MapView({ plan, selectedId, onSelect, heat, hour, metric, showHeat, focus }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MLMap | null>(null)
  const [ready, setReady] = useState(false)
  const planRef = useRef(plan)
  const onSelectRef = useRef(onSelect)
  useEffect(() => {
    planRef.current = plan
    onSelectRef.current = onSelect
  })
  const markers = useRef<Marker[]>([])
  const truck = useRef<Marker | null>(null)
  const heatFC = useRef<FeatureCollection<Point> | null>(null)
  const weights = useRef<Float32Array | null>(null)

  // ---- create the map once
  useEffect(() => {
    const map = new MLMap({
      container: container.current!,
      style: mapStyle(),
      center: [-96, 38],
      zoom: 3.6,
      attributionControl: { compact: true },
    })
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')

    map.on('load', () => {
      const firstSymbol = map.getStyle().layers.find((l) => l.type === 'symbol')?.id
      for (const id of ['heat', 'routes', 'risk', 'checkpoints', 'stops']) {
        map.addSource(id, { type: 'geojson', data: EMPTY })
      }
      map.addLayer({
        id: 'heat', type: 'heatmap', source: 'heat',
        paint: {
          'heatmap-weight': ['get', 'w'],
          'heatmap-intensity': HEAT_INTENSITY,
          'heatmap-color': HEAT_RAMP,
          'heatmap-opacity': 0.9,
        },
      }, firstSymbol)
      map.addLayer({
        id: 'routes-casing', type: 'line', source: 'routes',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: { 'line-color': '#ffffff', 'line-width': 7, 'line-opacity': 0.9 },
      })
      map.addLayer({
        id: 'routes-line', type: 'line', source: 'routes',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: { 'line-color': ['get', 'color'], 'line-width': 4, 'line-opacity': 0.75 },
      })
      map.addLayer({
        id: 'route-selected', type: 'line', source: 'routes',
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        filter: ['==', ['get', 'id'], ''],
        paint: { 'line-color': ['get', 'color'], 'line-width': 11 },
      })
      map.addLayer({
        id: 'risk', type: 'line', source: 'risk',
        layout: { 'line-join': 'round', 'line-cap': 'butt' },
        paint: { 'line-color': LEVEL_MATCH, 'line-width': 5 },
      })
      map.addLayer({
        id: 'routes-hit', type: 'line', source: 'routes',
        paint: { 'line-color': '#000', 'line-width': 16, 'line-opacity': 0 },
      })
      map.addLayer({
        id: 'checkpoints', type: 'circle', source: 'checkpoints',
        paint: {
          'circle-color': LEVEL_MATCH,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, ['case', ['get', 'sel'], 4, 2.5], 9, ['case', ['get', 'sel'], 7, 4]],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['case', ['get', 'sel'], 1.5, 0.8],
          'circle-opacity': ['case', ['get', 'sel'], 1, 0.55],
          'circle-stroke-opacity': ['case', ['get', 'sel'], 1, 0.55],
        },
      })
      map.addLayer({
        id: 'stops', type: 'circle', source: 'stops',
        paint: {
          'circle-color': ['match', ['get', 'kind'], 'rest', '#1e3a8a', '#f59e0b'],
          'circle-radius': 6, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
        },
      })

      map.on('click', 'routes-hit', (e) => {
        const id = e.features?.[0]?.properties?.id
        if (id) onSelectRef.current(String(id))
      })
      map.on('click', 'checkpoints', (e) => {
        const f = e.features?.[0]
        if (!f) return
        const route = planRef.current?.routes.find((r) => r.id === f.properties?.route)
        const cp = route?.checkpoints[Number(f.properties?.i)]
        if (!route || !cp) return
        new Popup({ closeButton: true, maxWidth: '260px' })
          .setLngLat([cp.lon, cp.lat])
          .setHTML(
            `<div class="pop"><div class="pop-title">Route ${esc(route.id)} · mile ${cp.mile.toFixed(0)}</div>
             <div class="pop-level" style="background:${LEVEL_COLORS[cp.level]}">${esc(cp.level_name)}</div>
             <div>ETA ${esc(formatAt(cp.eta, cp.utc_offset_s, cp.tz, true, cp.tz_name))}</div>
             <div>Wind ${cp.wind_mph.toFixed(0)} mph (gusts ${cp.gust_mph.toFixed(0)})</div>
             <div>Rain ${cp.rain_in_hr.toFixed(2)} in/hr · Snow ${cp.snow_in_hr.toFixed(2)} in/hr</div>
             <div>Temp ${cp.temp_f.toFixed(0)}°F</div>
             ${cp.drivers.length ? `<div class="pop-why">${cp.drivers.map(esc).join('<br/>')}</div>` : ''}</div>`,
          )
          .addTo(map)
      })
      map.on('click', 'stops', (e) => {
        const p = e.features?.[0]?.properties
        if (!p) return
        new Popup({ maxWidth: '240px' })
          .setLngLat((e.features![0].geometry as Point).coordinates as [number, number])
          .setHTML(`<div class="pop"><div class="pop-title">${p.kind === 'rest' ? '10-hour rest' : '30-min break'}</div>
            <div>Mile ${Number(p.mile).toFixed(0)} · ${esc(String(p.when))}</div><div class="pop-why">Hours-of-service rule</div></div>`)
          .addTo(map)
      })
      for (const layer of ['routes-hit', 'checkpoints', 'stops']) {
        map.on('mouseenter', layer, () => (map.getCanvas().style.cursor = 'pointer'))
        map.on('mouseleave', layer, () => (map.getCanvas().style.cursor = ''))
      }
      setReady(true)
    })

    const ro = new ResizeObserver(() => map.resize())
    ro.observe(container.current!)
    return () => {
      ro.disconnect()
      map.remove()
      mapRef.current = null
    }
  }, [])

  const selected = useMemo(() => plan?.routes.find((r) => r.id === selectedId) ?? null, [plan, selectedId])

  // ---- routes, checkpoints, stops, end markers (when a new plan arrives)
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    markers.current.forEach((m) => m.remove())
    markers.current = []
    if (!plan) {
      for (const id of ['routes', 'checkpoints', 'stops', 'risk']) (map.getSource(id) as GeoJSONSource).setData(EMPTY)
      return
    }
    const lines: Feature<LineString>[] = plan.routes.map((r) => ({
      type: 'Feature',
      properties: { id: r.id, color: routeColor(r.id) },
      geometry: { type: 'LineString', coordinates: r.geometry },
    }))
    ;(map.getSource('routes') as GeoJSONSource).setData({ type: 'FeatureCollection', features: lines })

    const first = plan.routes[0]
    const start = first.geometry[0]
    const end = first.geometry[first.geometry.length - 1]
    for (const [pos, cls, title] of [[start, 'pin pin-start', 'Origin'], [end, 'pin pin-end', 'Destination']] as const) {
      const el = document.createElement('div')
      el.className = cls
      el.title = title
      markers.current.push(new Marker({ element: el }).setLngLat(pos).addTo(map))
    }

    const bounds = new LngLatBounds()
    plan.routes.forEach((r) => r.geometry.forEach((c) => bounds.extend(c)))
    map.fitBounds(bounds, { padding: { top: 60, bottom: 170, left: 60, right: 60 }, duration: 800 })

    const pts = plan.heatmap_grid.points
    const midLat = pts.length ? pts.reduce((s, p) => s + p[1], 0) / pts.length : 38
    map.setPaintProperty('heat', 'heatmap-radius', heatRadius(plan.heatmap_grid.spacing_mi, midLat))
  }, [plan, ready])

  // ---- selection styling + per-route layers
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready || !plan) return
    const sel = selectedId ?? ''
    map.setFilter('route-selected', ['==', ['get', 'id'], sel])
    map.setPaintProperty('routes-line', 'line-opacity', ['case', ['==', ['get', 'id'], sel], 0, 0.7])

    const cps: Feature<Point>[] = []
    for (const r of plan.routes) {
      r.checkpoints.forEach((cp, i) => {
        cps.push({
          type: 'Feature',
          properties: { route: r.id, i, level: cp.level, sel: r.id === sel },
          geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] },
        })
      })
    }
    // Selected route's checkpoints last so they draw on top.
    cps.sort((a, b) => Number(a.properties!.sel) - Number(b.properties!.sel))
    ;(map.getSource('checkpoints') as GeoJSONSource).setData({ type: 'FeatureCollection', features: cps })
    ;(map.getSource('risk') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: selected ? riskSegments(selected) : [],
    })
    const tzCp = selected?.checkpoints[0]
    ;(map.getSource('stops') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: (selected?.stops ?? []).map((s) => ({
        type: 'Feature',
        properties: { kind: s.kind, mile: s.mile, when: tzCp ? formatAt(s.start, tzCp.utc_offset_s, tzCp.tz, true, tzCp.tz_name) : '' },
        geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      })),
    })
  }, [plan, selected, selectedId, ready])

  // ---- heatmap data (built once per dataset; weights updated in place on every slider tick)
  useEffect(() => {
    if (!heat) {
      heatFC.current = null
      weights.current = null
      return
    }
    heatFC.current = {
      type: 'FeatureCollection',
      features: heat.points.map((p) => ({ type: 'Feature', properties: { w: 0 }, geometry: { type: 'Point', coordinates: p } })),
    }
    weights.current = new Float32Array(heat.points.length)
  }, [heat])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const src = map.getSource('heat') as GeoJSONSource
    if (!heat || !heatFC.current || !weights.current || !showHeat) {
      src.setData(EMPTY)
      return
    }
    const w = weightsAt(heat, metric, hour, weights.current)
    heatFC.current.features.forEach((f, i) => (f.properties!.w = w[i]))
    src.setData(heatFC.current)
  }, [heat, hour, metric, showHeat, ready])

  // ---- truck position for the slider time
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    if (!plan || !selected) {
      truck.current?.remove()
      truck.current = null
      return
    }
    const base = heat?.hours[0] ?? Math.floor(plan.meta.departure / 3600) * 3600
    const pos = positionAt(selected, base + hour * 3600 - plan.meta.departure)
    if (!truck.current) {
      const el = document.createElement('div')
      el.className = 'truck'
      el.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18"><path fill="#fff" d="M3 6h11v9H3zM14 9h4l3 3v3h-7z"/><circle cx="7" cy="17" r="2" fill="#fff"/><circle cx="17" cy="17" r="2" fill="#fff"/></svg>'
      el.title = 'Truck position at the selected forecast time'
      truck.current = new Marker({ element: el }).setLngLat(pos).addTo(map)
    } else {
      truck.current.setLngLat(pos)
    }
  }, [plan, selected, hour, heat, ready])

  useEffect(() => {
    if (focus && mapRef.current) mapRef.current.flyTo({ center: [focus.lon, focus.lat], zoom: Math.max(mapRef.current.getZoom(), 7), duration: 700 })
  }, [focus])

  return <div ref={container} className="map" />
}
