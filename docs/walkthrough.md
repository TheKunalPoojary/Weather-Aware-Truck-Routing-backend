# Loom walkthrough outline (target 7–8 minutes)

Scoring reminder: 40% routes/weather/risk/recommendation logic, 40% UI/map/heatmap
smoothness, 15% code quality, 5% docs and walkthrough. Spend time in that proportion.

Before recording: plan Seattle → Denver once so routes and weather are cached and the demo
is fast. Have this repo open in an editor on `routing/domain/`.

## 1. The problem and the result (0:00–0:45)

- One sentence: pick the safest of three truck routes using weather at the time the truck
  actually gets to each point, its load, and travel time.
- Show the hosted app. Point at the three routes, the recommendation box and the heatmap.

## 2. Plan a trip live (0:45–2:30)

- Enter Seattle → Denver, departure in a couple of hours, 35,000 lb, 25 mi sampling.
- Route cards: time, distance, average risk, Severe-or-worse miles, worst level, risk bar.
- Read the recommendation reason out loud: it explains the winner against the runner-up and,
  if a faster route lost, why it lost.
- Click a checkpoint: ETA, wind/rain/snow each with its own level, and the deciding reason.
- Hover and click routes and labels: selection is instant (only paint properties change).

## 3. Load weight changes the answer (2:30–3:30)

- Re-plan the same trip at 25,000 lb and then 45,000 lb (routes come from cache, so it is quick).
- Explain the load rules: 45–54 mph wind becomes No Travel above 30,000 lb; 35–44 mph becomes
  Severe above 40,000 lb. Show a checkpoint reason like "Wind 47 mph with 35,000 lb load".
- If today's weather is calm, show the test `test_plan_recommends_safe_route_over_fast_windy_one`
  instead: a gale on the fastest route makes it No Travel, and the safer route wins.

## 4. Heatmap and slider (3:30–4:45)

- Drag the slider 0 → 48 h, then press play. Truck markers move along each route.
- Explain why it is smooth: the heatmap data loads once per plan (~45 KB); each slider step
  only changes which hour property the map reads. Measured about 1 ms per step.
- Explain why it is drawn as soft circles instead of a density heatmap: colors always match the
  legend, even at the edge of the corridor.

## 5. Code tour (4:45–6:45)

- `domain/risk.py`: thresholds and load rules as data; the edge-case choices (0.25 in/hr rain
  is High; No Travel starts strictly above 1.00 / 3.0).
- `domain/checkpoints.py`: checkpoints every N miles, each covering half the gap to its
  neighbours so risk miles add up to the route length; ETA from per-segment durations.
- `domain/recommend.py`: the ranking tuple and the reason text.
- `services/routes.py`: HERE truck mode or OSRM; forcing a third route with via-points and
  dropping duplicates or very slow detours.
- `services/weather.py`: one forecast per 0.1° cell, batched and cached.
- Tests: 119 backend (table-driven boundaries, mocked APIs, end-to-end API) and 25 frontend.

## 6. Trade-offs and next steps (6:45–7:30)

- OSRM is a car profile, so durations are scaled by 1.12; HERE truck mode fixes that when a key is set.
- The public OSRM server is slow and rate limited; self-host OSRM or use HERE in production.
- Not covered: driver hours-of-service, road closures, gusts (sustained wind only, per spec).
