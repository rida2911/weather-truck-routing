# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest route. It weighs the weather along each route, the load weight and the travel time.

**Live demo:** https://weather-truck-routing-p289.onrender.com (free Render instance: the first load after a while can take ~50 s while it wakes up) · **Walkthrough video (5 min, captioned):** https://drive.google.com/file/d/1-U84xMqUCOIGwSSRLS0YNNQAUwU5dtiT/view

![screenshot](docs/screenshot.jpg)

## What it does

1. The driver enters an origin, a destination, a departure time and a load weight.
2. The backend gets **3 route options** from OSRM.
3. Each route is sampled every **10, 25 or 50 miles** (the user picks). For every checkpoint the app works out the truck's **estimated arrival time**. It then reads the hourly forecast **for that place at that time** from Open-Meteo.
4. Each checkpoint is scored with the **risk and load rules** from the brief.
5. Routes are ranked and the safest one is **recommended**, with a one-line reason.
6. The map shows:
   - all routes, with the selected one coloured by risk
   - checkpoints (click one for its details)
   - ETAs and driver rest stops
   - a **weather heatmap along the corridor** with a **0–48 h forecast slider** and play button
   - a truck marker that shows where the truck would be at the selected hour

## Risk logic

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

**Load rules:**
- 55 mph or more is No Travel for any load.
- 45–54 mph with more than 30,000 lb is No Travel.
- 35–44 mph with more than 40,000 lb is Severe.

**How the rules are applied:**
- A checkpoint's level is the **worst** of its wind, rain and snow levels, after the load rules.
- **Band edges:** every band includes its lower bound, so 25 mph is Moderate and 0.25 in/hr is High. The brief writes the top bands as "> 1.00" and "> 3.0", so exactly 1.00 in/hr of rain and 3.0 in/hr of snow stay Severe.
- **Units:** rain is Open-Meteo `rain + showers`, converted from mm to inches. Snow is `snowfall`, converted from cm to inches. Both are amounts per hour. Wind is the sustained 10 m wind speed. Gusts are shown but are not part of the rules.
- **Miles per level:** each checkpoint covers the road halfway to its neighbours. Risk miles therefore add up exactly to the route length and do not depend on where the samples fall.

All of this is in [`backend/planner/services/risk.py`](backend/planner/services/risk.py) and covered by unit tests.

## Recommendation

Routes are sorted by these keys, in order (lower is better):

1. **No Travel miles.** These are worse than Severe, so they come first.
2. **Severe miles**
3. **High miles**
4. **Average risk.** This is the mile-weighted level, from 0 to 4. Differences smaller than 0.1 count as a tie, so a near-identical risk score never picks a route that is hours longer.
5. **Travel time.** This includes rest stops.

The reason shown in the UI names the first key that separated the winner from the runner-up. For example: *"Route B has the fewest Severe miles (0 mi vs 42 mi on Route A)."* If every route crosses No Travel conditions, the app says so and suggests a later departure or a lighter load.

## Arrival times

- **Truck speed:** OSRM's travel time for each road segment is kept, but capped so the truck never goes faster than **65 mph** (`TRUCK_MAX_MPH`). Public routers use a car profile.
- **Hours of service (on by default):** a 30-minute break after 8 hours of driving and a 10-hour rest after 11 hours. These come from the FMCSA rules for property-carrying drivers. On a long trip they change when the truck reaches later checkpoints, and so which forecast hour applies.
- **Between hours:** the forecast is interpolated linearly between hourly values, so the weather matches the exact ETA.
- **Time zones:** ETAs are shown in each checkpoint's local time zone, as returned by Open-Meteo.

## Getting 3 routes

OSRM often returns only one or two alternatives on long trips. When it does, the backend adds candidates by routing through via points. These sit about 15% of the trip distance to either side of the fastest route: both sides at its midpoint, and one side each at 35% and 65% of the way along. The backend then:
- drops candidates that are more than 80% the same road as a route it already kept
- drops candidates that take more than 1.6× the fastest time

The result is three options that really differ.

## Heatmap

- **Grid:** the backend builds a grid along the corridor around all routes (about 180 points), sized so that long trips stay fast. The frontend fetches 49 hourly frames (0–48 h after departure) **once**.
- **Slider:** moving the slider blends between two hours on the client and updates a MapLibre GL heatmap layer (WebGL). There are no network calls while scrubbing, so the slider and playback stay smooth.
- **Colours:** the kernel radius and intensity are normalised to the grid spacing. Heatmap colours therefore line up with the risk legend: green for Low through purple for No Travel.
- **Layers:** the heatmap can show **Risk**, which includes the load rules, or raw **Wind**, **Rain** or **Snow**.

## Tech

- **Backend:**
  - Django 5/6 and Django REST Framework, with no database (the app is stateless)
  - A shared file cache for forecasts (30 minutes) and geocoding (1 day)
  - Retries with backoff on all third-party calls
- **Frontend:** React 19, TypeScript, Vite and MapLibre GL. No UI framework, plain CSS.
- **APIs (all free, no keys needed):**
  - [OSRM](https://project-osrm.org/) for routing
  - [Open-Meteo](https://open-meteo.com/) for hourly forecasts (several locations per request)
  - [Photon](https://photon.komoot.io/) for place search, with Nominatim as a fallback
  - CARTO Positron for the basemap

```
backend/
  planner/services/
    routing.py    OSRM + via-point alternatives + duplicate filter
    weather.py    Open-Meteo batching, unit conversion, interpolation, cache
    risk.py       risk + load rules
    hos.py        hours-of-service clock
    planner.py    checkpoints, scoring, ranking, heatmap frames
    corridor.py   heatmap grid
    mock.py       offline providers (PROVIDERS=mock)
  planner/tests/  50 tests (rules, HOS, geometry, ranking, weather parsing, API)
frontend/src/
  components/     TripForm, PlaceInput, RouteCards, RouteDetails, MapView, ForecastPanel
  lib/            heat (blending, truck position, risk segments), format, colors
```

### API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/geocode?q=` | Place suggestions |
| POST | `/api/plan/prepare` | Body: `{origin:{lat,lon}, destination:{lat,lon}, departure (ISO), load_lbs, interval_mi: 10\|25\|50, hos}`. Builds routes, checkpoints and ETAs. Returns a `plan_id` and the forecast points needed |
| POST | `/api/plan/score` | Body: `{plan_id, forecasts?}`. Scores risk, ranks routes and returns routes, checkpoints, the recommendation and the heatmap grid |
| POST | `/api/plan` | Both steps in one call, with server-side weather |
| POST | `/api/heatmap` | Body: `{points, departure, load_lbs, forecasts?}`. Returns 49 hourly frames of risk, wind, rain and snow |

### Who fetches the weather

Free weather APIs rate-limit by IP address, and shared hosts like Render send traffic from IPs used by many apps. Open-Meteo returned HTTP 429 to the server there. Planning therefore runs in two steps:

1. Django works out the routes, checkpoints and ETAs, and lists the forecast points it needs.
2. The forecast is fetched with the exact same Open-Meteo request either by the server (`WEATHER_SOURCE=server`, the default) or by the browser (`WEATHER_SOURCE=client`, used on Render). In browser mode the raw responses are posted back to Django.

**All** unit conversion, interpolation, risk rules, ranking and heatmap scoring stay in Django in both modes. The browser is only a pass-through for the forecast download.

## Run locally

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
DJANGO_DEBUG=1 python manage.py runserver        # http://127.0.0.1:8000

# frontend (another terminal)
cd frontend
npm install
npm run dev                                      # http://localhost:5173, proxies /api to Django
```

**Offline demo:** `PROVIDERS=mock` serves synthetic routes and a moving storm, with no internet needed. The UI shows a "Demo mode" banner. Add `?basemap=none` to the URL to skip the map tiles.

**Tests:**

```bash
cd backend && python manage.py test planner
cd frontend && npx tsc -b && npm run lint
```

## Deploy

The `Dockerfile` builds the React app and serves it from Django through WhiteNoise, so there is one service and one URL.

- **Render:** New + → Blueprint → pick this repo. It uses `render.yaml`.
- **Any Docker host:** `docker build -t truck-routing . && docker run -p 8000:8000 -e DJANGO_ALLOWED_HOSTS=localhost truck-routing`

## Limitations and next steps

- **Car routing:** the public OSRM server routes for cars, so bridge heights, hazmat and truck restrictions are not considered. A truck profile (OpenRouteService `driving-hgv`, HERE or a self-hosted OSRM) is a drop-in change in `routing.py`.
- **Public API limits:** the free public APIs have rate limits. For production, use a paid Open-Meteo plan (`OPEN_METEO_API_KEY`) and a self-hosted router.
- **Forecast range:** departures are limited to the next 7 days, where hourly forecasts are still useful.
- **Possible next steps:**
  - suggest the safest departure window by re-running the plan every 3 hours
  - per-checkpoint road-condition alerts (NWS)
  - visibility and ice risk
