# Campus Navigator: Robert H. Smith Faculty of Agriculture, Food & Environment (Rehovot)

A free, installable, offline-capable PWA that shows the 2015 faculty map on a real
map, lets you search rooms and buildings (Hebrew or English), and routes you from
your GPS position with live re-routing. The UI is bilingual (Hebrew/English) with
a top-bar switch (Hebrew by default); the 2015 overlay poster switches language
too. Stack: Next.js (App Router)
+ TypeScript, Leaflet, OpenStreetMap tiles and data, a service worker. No API keys, no paid services.

## Status (read this first)

This is a **v1 with known data-quality gaps**. Things to check before relying on it:

- **Georeference is automatic and not yet verified on the ground.** The poster is registered
  to the faculty's own Google My Maps placemarks (`data/faculty-places.json`). The fit is
  north-up (scale + translation): 22 of 27 poster building centroids land within 12 m,
  median residual ~8.6 m, scale 0.41 m per poster pixel. The poster's own 50 m scale bar
  does not agree with this scale, so treat distances with care.
- **Routing goes to buildings, not rooms.** A room search routes to the building that holds it.
  Routing inside buildings is out of scope.
- **Buildings and rooms come from `config/rooms.json`** (transcribed from the English legend;
  65 rooms and units in 27 buildings). Only 23 buildings have a location. Four are unlocated
  (Ariowitsch C, Plant Institute H, Laboratory Teaching Building, Deanship of Student Affairs),
  and five have ambiguous matches (see `data/hierarchy.json`). Buildings with no location are not routable.
- **Room numbers** are cross-checked against the OCR output (`data/hierarchy.json` lists any not
  seen). Hebrew names for rooms are not yet available; only building names have Hebrew, taken from the KML.
- Hebrew text in the poster comes **only from Tesseract OCR output**. No Hebrew was read by eye.

## Manual corrections: `config/overrides.json`

All manual fixes live in one file, which the build reads. Edit it, then run
`npm run data:build` (and `npm run build` for code changes).

| Section | What it does |
|---|---|
| `georef.control_points` | Poster pixel → lat/lng pairs. Needs ≥3 entries; they **replace** the automatic georeference. Pixel coordinates are in the 2336×1652 poster space. |
| `buildings` | Per-building location fixes keyed by building id from `config/rooms.json`: `kml_name` (exact placemark name) or `lat`/`lng`. |
| `destinations.overrides` | Per-entry fixes keyed by id (`b-<building>` or `r-<building>-<n>`): `name_en`, `rooms`, `hidden`, `search_aliases`. |
| `graph.add_edges` | Force a walkable connection: `[[lat1,lng1],[lat2,lng2]]`. |
| `graph.block_ways` | OSM way ids to exclude from routing. |

The three control points in the file are **unverified examples** (gate locations). Replace
them with landmarks you can check on the poster and on a map.

## Project layout

```
app/                 Next.js App Router (layout, page, global CSS)
components/          CampusMap (Leaflet), RegisterSW
lib/routing.js       Dijkstra (binary heap), nearest node, off-route distance
lib/search.js        Bilingual search (niqqud-insensitive, prefix, room numbers, aliases)
public/              manifest, service worker, icons, north-up poster overlay, data/*.json
config/overrides.json  manual corrections (see above)
scripts/             data pipeline (OCR, georeference, graph, overlay)
data/                intermediate outputs and OSM dumps
vendor/tessroot/     vendored Tesseract 5.5 with heb/eng/osd data (for the pipeline)
tests/               node:test unit tests for routing and search
```

## Data pipeline

```
bash scripts/setup_tesseract.sh      # one-time: vendors tesseract + heb/eng data (needs sudo apt)
python3 scripts/fetch_osm_named.py   # OSM Overpass fetch (named objects in Rehovot)
python3 scripts/fetch_osm_campus.py  # OSM Overpass fetch (campus geometry)
python3 scripts/compare_layouts.py   # Hebrew vs English poster alignment
python3 scripts/ocr_poster.py data/map-eng-2015-aligned.png eng eng
python3 scripts/ocr_poster.py data/map-heb-2015.png heb heb
python3 scripts/ocr_mapregion.py data/map-eng-2015-aligned.png eng eng
python3 scripts/build_destinations_draft.py
npm run data:build                   # georeference + hierarchy + destinations + graph + overlay
```

## Develop

```
npm install
npm test          # node:test unit tests (routing, search)
npm run dev       # http://localhost:3000
npm run build && npm start
```

On a desktop, tap the map to set your location (GPS is not available there). The round
location button at the bottom right enables GPS and centers the map on you. Panning
and zooming are locked to the campus overlay.

## Deploy to Vercel (free Hobby tier)

1. Create a GitHub repository and push this folder:
   ```
   git remote add origin https://github.com/<you>/agri-campus-nav.git
   git push -u origin main
   ```
2. In Vercel: **Add New → Project → Import** the repository. Framework preset: **Next.js**.
   No environment variables are needed. Click **Deploy**.
3. The service worker and manifest are served from `/sw.js` and `/manifest.webmanifest`.
   Open the site on your phone over HTTPS (Vercel provides this). GPS and install prompts
   need HTTPS. Use "Add to Home Screen" to install.

## Offline behaviour

- The app shell, poster overlay, destinations and walkway graph are precached on first visit.
- Map tiles are cached as you view them. Tiles you have never viewed are not available
  offline. Pre-viewing the campus once while online populates the cache.
- Routing runs entirely in the browser, so it works offline once the data is cached.

## Licences and attribution

Map data © OpenStreetMap contributors (ODbL). Basemap tiles: Esri WorldStreetMap (free, no key), with the official OSM tile server as automatic fallback. (CARTO Voyager was used previously but now requires an API key.) Poster © The Center for Computational
Geography, The Hebrew University of Jerusalem (2015); used here for navigation with
attribution. Check the poster's terms before publishing commercially.
