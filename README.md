# Weather-Aware Truck Routing — Backend (Django API)

Django REST API that plans truck routes, samples weather at each checkpoint's arrival
time, classifies risk with load rules, and recommends the safest route.

- **Frontend repo:** [Weather-Aware-Truck-Routing-frontend](https://github.com/TheKunalPoojary/Weather-Aware-Truck-Routing-frontend)
- **Live API:** _add the hosted URL here_
- **Walkthrough:** _add the Loom link here_ (outline in [docs/walkthrough.md](docs/walkthrough.md))

## What it does

- Enter origin, destination, departure date/time, load weight and a sampling interval (10 / 25 / 50 mi).
- Get 3 route options from a routing API.
- Sample weather at each checkpoint at the truck's **estimated arrival time** there.
- Classify risk with the wind / rain / snow thresholds and load rules.
- Recommend a route: fewest Severe miles, then fewest High miles, then lowest average risk,
  then shortest time, and say why in plain words.
- Map every route colored by risk, with checkpoints (ETA, weather, level, reason), route
  labels and summary cards.
- Weather-risk heatmap along the trip corridor with a 0–48 h forecast slider, play button and
  truck markers showing where each truck would be at that hour.

No API keys are needed: OSRM, Photon, Open-Meteo and OpenFreeMap are free. Add a HERE key to
route with a real truck profile that honors the load weight.

## How a request flows

```
Browser ──POST /api/plan/──▶ Django
                              ├─ routes:   HERE truck / OSRM ─▶ up to 3 distinct routes (cached)
                              ├─ checkpoints every N mi + ETA from per-segment durations
                              ├─ weather:  Open-Meteo hourly, batched per 0.1° cell (cached)
                              ├─ risk:     thresholds + load rules at each checkpoint's ETA
                              └─ ranking:  (No Travel mi, Severe mi, High mi, avg risk, time)
        ◀── routes, checkpoints, summaries, recommendation, plan_id

Browser ──GET /api/heatmap/?plan_id──▶ corridor grid × hours 0–48 → risk levels
        ◀── compact arrays; the slider only switches the hour the map layer reads
```

The domain logic (`routing/domain/`) is pure Python with no I/O, so it is tested
directly; the services wrap the external APIs and are tested with mocked HTTP.

## Stack

| Layer | Choice |
|---|---|
| Framework | Django 5.1, Django REST Framework, async `httpx` |
| Cache | Redis if `REDIS_URL` is set; otherwise a file cache shared by all workers |
| Routing | HERE Routing v8 truck mode when `HERE_API_KEY` is set; otherwise OSRM (no key) |
| Geocoding | Photon / OpenStreetMap (no key) |
| Weather | Open-Meteo hourly forecast (no key) |
| Tests | pytest, pytest-django, respx (mocked HTTP), ruff |

## Project layout

```
config/                  Django settings and root URLs
routing/
  api/                   views, serializers, urls (HTTP layer)
  domain/                pure logic: risk, checkpoints, forecast, recommend, corridor (no I/O)
  services/              external API clients: routes, weather, geocode, planner, heatmap
  tests/
Dockerfile               production image (gunicorn)
render.yaml              Render blueprint for hosting
docker-compose.yml       production-like local run (API + Redis)
.env.example             all settings
docs/walkthrough.md      Loom walkthrough outline
```

## Run locally

Requirements: Python 3.11+.

```bash
cp .env.example .env    # works as is (dev mode); add HERE_API_KEY for truck-aware routing
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python manage.py runserver    # http://localhost:8000
```

Then run the [frontend](https://github.com/TheKunalPoojary/Weather-Aware-Truck-Routing-frontend) with `pnpm dev`; it proxies `/api` to port 8000.

Production-like run in Docker (with Redis):

```bash
docker compose up --build
```

## Deploy

**Render (free tier):** in Render choose *New → Blueprint* and pick this repo. `render.yaml`
creates the web service, generates a secret key and sets the health check. Then set
`CORS_ALLOWED_ORIGINS` to the frontend's URL, and optionally `HERE_API_KEY`.

Any other Docker host works too: set `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false`,
`DJANGO_ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS`, and optionally `REDIS_URL`. The container
listens on `$PORT` (default 8000).

Note: the public OSRM demo server is shared and rate limited, so planning can take 5–15 s
on a cold cache. A HERE key or a self-hosted OSRM (`OSRM_URL`) makes it faster.

## Tests and lint

```bash
.venv/bin/pytest
.venv/bin/ruff check .
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health/` | Liveness check |
| POST | `/api/plan/` | Routes, checkpoints, risk, recommendation |
| GET | `/api/heatmap/?plan_id=` | Corridor grid with hourly risk scores h0–h48 |
| GET | `/api/geocode/?q=` | Place autosuggest (proxied, keeps keys server-side) |

`POST /api/plan/` body:

```json
{
  "origin": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"},
  "destination": {"lat": 39.7392, "lon": -104.9903, "label": "Denver, CO"},
  "departure": "2026-12-14T08:00:00Z",
  "load_lbs": 35000,
  "interval_miles": 25
}
```

Validation: departure not in the past and within 14 days (forecast horizon),
load 1–80,000 lb, interval one of 10/25/50, origin ≠ destination.

## Risk rules and assumptions

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

Load rules (applied to wind):

- ≥ 55 mph: No Travel for any load
- 45–54 mph and load > 30,000 lb: No Travel
- 35–44 mph and load > 40,000 lb: Severe

Interpretation choices:

- Ranges where the spec shares an edge (e.g. rain 0.25) use the lower bound inclusive:
  0.25 in/hr is High. Severe's upper bound for rain and snow is inclusive because
  No Travel starts strictly above 1.00 / 3.0.
- Rain = Open-Meteo `rain + showers` (liquid only, so snow is not counted twice).
- If Open-Meteo refuses a request (its free daily limit is per IP, which shared hosts can
  exhaust), weather comes from the US National Weather Service instead: US only, on a coarser
  0.5° grid.
- Wind = sustained 10 m wind speed.
- Checkpoint risk = worst of wind (after load rules), rain and snow.
- Checkpoints sit at mile 0, N, 2N, … and at the destination. Each one covers half the gap to
  its neighbours on both sides, so risk miles add up exactly to the route length.
- Checkpoint ETA = departure + travel time to that mile, interpolated from the routing API's
  per-section durations. Weather at the ETA is linearly interpolated between forecast hours.
- Ranking key: `(no_travel_miles, severe_miles, high_miles, avg_risk, duration)`.
  No Travel ranks above Severe so a blocked route never wins. Average risk is distance-weighted
  (Low 0 … No Travel 4). Miles are compared at 0.1 mi and average risk at 0.01, so float noise
  never decides. If every route crosses No Travel conditions, the best one is still shown
  with a warning to delay departure.
- Route options: the provider's alternatives first. If fewer than 3 distinct routes come back,
  extra routes are requested through via-points beside the trip midpoint. A candidate is
  dropped if more than 85% of it overlaps a route already chosen, or if it takes over 1.5x
  the fastest route's time. Routes are labelled A, B, C from fastest to slowest.
- OSRM routes use car speeds, so their durations are multiplied by `TRUCK_DURATION_FACTOR`
  (default 1.12). HERE truck mode already accounts for the truck and its gross weight.
- Weather is fetched per 0.1° grid cell (~7 mi), shared by nearby checkpoints and overlapping
  routes, and cached for 30 minutes.
- The recommendation reason compares the winner with the runner-up and, if a faster route
  lost, with that route too.
- Heatmap hour 0 = departure time. The slider runs 0–48 h; truck markers show where each
  route's truck would be at that hour (interpolated between checkpoint ETAs).
- Heatmap grid: points within 30 mi of any route, aligned to the 0.1° weather grid, spaced so
  there are ~500 points whatever the trip length. Each point gets the same risk rules
  (including the load rules) for every hour 0–48. The response is compact arrays (~45 KB);
  the frontend builds GeoJSON once, and the slider only changes which hour property the map
  layer reads, so moving it never refetches. Measured cost per slider step: ~1 ms.
- The heatmap is drawn as soft blurred circles colored by each cell's own risk level, not
  MapLibre's density `heatmap` layer: a density heatmap sums neighbouring cells, so the same
  level would show different colors at the corridor's edge versus its middle.
- Without Redis, the cache is a file cache in `.cache/`, shared by all worker processes,
  so a plan saved by one worker is found by the heatmap request on another.
- Out of scope: driver hours-of-service rules and truck-specific speed limits beyond what the routing API provides.
