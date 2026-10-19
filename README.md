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
- **Buildings and rooms come from `config/rooms.json`** (transcribed from the English legend,
  plus the faculty's Hebrew room list). Every building is located: six are ambiguous matches
  (several Google My Maps placemarks fit the keyword — see `data/hierarchy.json`), and the rest
  are exact. Buildings with no location would not be routable; there are none right now.
- **Location is GPS only.** "My location" comes from the browser's geolocation API and nothing
  else: tapping the map does not move the marker. `/click` is the exception — see *Location* below.
- **Kennedy-Leigh A** is entered from its west side (facing Koret Plaza, the usual way in) or
  from its east side (Brody Boulevard); the router picks whichever is cheaper from where you
  stand. A route from Franklin Alper now crosses Koret Plaza and enters the west side.
- **Abrahams Auditorium (room 15)** is set to the Franklin Alper building via
  `buildings.abrahams-auditorium.same_as` (user-provided: the auditorium is inside Franklin
  Alper). The poster legend groups it elsewhere, so this is an override, not a data fix.
- **Room numbers** are cross-checked against the OCR output (`data/hierarchy.json` lists any not
  seen). Buildings and rooms carry Hebrew names from the faculty's room list, with the Google My
  Maps names kept as search aliases (see *Hebrew names* below).
- Hebrew text in the poster comes **only from Tesseract OCR output**. No Hebrew was read by eye.
- **Walkable ground is OSM areas gated by aerial imagery.** OSM says *which* ground is open
  (`leisure=park`, `highway=pedestrian`, ...); the imagery says which part of it is actually
  pavement. Lawns, planting beds and tree canopy are removed from the crossable surface, so a
  route no longer cuts over Koret Plaza's lawn — it walks around it on the mapped footways (see
  *Walkable ground* below). This is a per-pixel classification of a 2026 Esri mosaic, not a
  survey: check `/walkability` before trusting an unusual crossing, and re-run
  `scripts/imagery_groundcover.py` if the imagery changes.

## Manual corrections: `config/overrides.json`

All manual fixes live in one file, which the build reads. Edit it, then run
`npm run data:build` (and `npm run build` for code changes).

| Section | What it does |
|---|---|
| `georef.control_points` | Poster pixel → lat/lng pairs. Needs ≥3 entries; they **replace** the automatic georeference. Pixel coordinates are in the 2336×1652 poster space. |
| `buildings` | Per-building location fixes keyed by building id from `config/rooms.json`: `lat`/`lng` (wins over everything), `kml_name` (exact placemark name), or `same_as` (id of another building this one sits inside, e.g. a hall inside a building — the location is copied, the name is not). |
| `destinations.overrides` | Per-entry fixes keyed by id (`b-<building>` or `r-<building>-<n>`): `name_en`, `rooms`, `hidden`, `search_aliases`. |
| `graph.add_edges` | Force a walkable connection: `[[lat1,lng1],[lat2,lng2]]`. |
| `graph.block_ways` | OSM way ids to exclude from routing. |
| `walkable.ground_cover` | Imagery ground-cover gating: `enabled`, `mode`, `thresholds`, `paths.width_m` (pavement strip kept around mapped walkways), `remove_vegetation`, `bypass_areas` (ground that stays crossable even though it reads as lawn). |
| `walkable.include_areas` / `extra_obstacles` | Hand-drawn walkable areas and blockers (they win over OSM). |

The three control points in the file are **unverified examples** (gate locations). Replace
them with landmarks you can check on the poster and on a map.

## Walkable ground: what the imagery says, not just what OSM tags say

OSM only maps the ways (footways, roads, steps) and some polygons (`leisure=park`,
`landuse=grass`, `highway=pedestrian`). A park polygon says the land is *open*, not that you may
walk across it: on this campus most of those polygons are ornamental lawn, planting beds and tree
rows that people walk **around** — Koret Plaza is the example that started this. Routing on OSM
tags alone happily drew a straight line over them.

`scripts/build_walkable.py` therefore gates the walkable areas with a per-pixel ground-cover
classification of the aerial imagery, and adds **shortcut edges** only where the ground is paved.

1. Walkable areas are collected (OSM polygons by tag, plus any you trace yourself) and clipped to
   the faculty precinct (`walkable.campus_boundary`, default: the OSM
   `amenity=university` polygon of the faculty, way 87092849). Nothing outside the faculty ever becomes cut-across ground.
2. Obstacles are removed: buildings, walls, fences, hedges, water, forest/scrub, planted beds,
   swimming pools and parking, each with a 1 m safety buffer. Closed barrier ways are stroked
   (a wall ring), not filled.
3. **Vegetated ground is removed.** `scripts/imagery_groundcover.py` classifies every 1 m pixel
   inside the precinct as paved / grass / tree from the imagery (see *Ground cover* below), and
   the router drops the grass/tree pixels. Only where the imagery shows pavement does the ground
   stay crossable. Vegetation within `walkable.ground_cover.paths.width_m` (5 m) of a mapped
   walkway is kept: the graph runs down the middle of a 2–3 m path and the classifier reads the
   verge beside it as lawn.
4. Every pair of existing graph nodes up to `max_shortcut_m` apart whose straight line stays on
   walkable ground (ends relaxed by `end_free_m`) becomes a candidate edge. A candidate is kept if
   it beats the current route by at least `min_saving_m` / `min_saving_frac`.
5. Shortcut edges are written as `[a, b, metres, cost]` with `cost = metres × off_path_penalty`.
   The router minimises **cost** but reports true **metres**, so a mapped walkway still wins when
   the two options are comparable, while a genuine shortcut (crossing a paved plaza) wins when it
   really is shorter.

The routing graph and the app both read the result:

- `public/data/graph.json` — shortcut edges only on paved ground.
- `public/data/destinations.json` — `nodes`: the walkway nodes a destination can be entered from
  (a leg may cross up to `walkable.params.final_leg_veg_m` = 10 m of lawn, which is what a
  building's own garden strip looks like).
- `public/data/walkable.json` — the areas, the obstacles, the ground-cover statistics and
  `ground_mask` (bbox + `/data/groundcover.png`), so `/walkability` draws exactly what the router
  decided: green = crossable, red = grass/tree removed, grey = buildings and other obstacles.

### Ground cover from aerial imagery

```
python3 scripts/imagery_groundcover.py data/imagery/campus-grid-z19.json
npm run data:build
```

`scripts/imagery_groundcover.py` resamples the tile mosaic into the routing frame at 1 m/px and
labels each pixel from colour and texture: excess-green `(2G−R−B)/(R+G+B)`, saturation,
brightness, and local grey-level texture (tree canopy is dark and rough, mown lawn is bright and
smooth, pavement is bright and unsaturated). Deep shade inside a lawn is closed up so
tree shadows do not punch holes in it. It writes `data/imagery-groundcover.png` (1 byte per pixel:
`0 other, 1 paved, 2 grass, 3 tree`) and a JSON with the bbox, thresholds and per-class areas.
Refit `walkable.ground_cover.thresholds` if the mosaic changes season or source and check
`data/_groundcover-review.png` (imagery tinted by class) before trusting it.

The classifier is deliberately judged by eye, not by the seed-based hold-out score in
`scripts/imagery_classify.py` (that script is the older, unsupervised draft): the imagery and the
OSM seeds disagree on exactly the question being asked — is a `leisure=park` polygon walkable —
so its accuracy number is meaningless here.

No imagery pixels are stored in the repository: only the derived class raster (72 KB) and the
1 m routing overlay (28 KB). The mosaic itself is fetched outside the app (Esri World Imagery
tiles), and the classifier works fully offline from it.

### Koret Plaza: crossable, but along its paths

Koret Plaza is the open ground between Franklin Alper/Fribourg/Kennedy-Leigh B and
Kennedy-Leigh A. OSM maps it only in patches, so `scripts/poster_walkable.py` traced it from the
2015 poster: seed a point you know is open, and the script flood-fills the poster's open (white)
ground inside a bounding box, throws away corridors narrower than `--min-width-m`, subtracts the
poster's grey buildings, simplifies the outline and writes `data/poster-areas.json` + a review
crop. The result is committed as `walkable.include_areas[0]` ("Koret Plaza", ~4 900 m²).

Since the imagery stage, that area is no longer crossed freely: the aerial view shows an
ornamental lawn with a tree row down the middle and paved footways around it, so the plaza's
*pavement* stays walkable (the plaza polygons and the footways through it survive) while the lawn
does not. Routes from Franklin Alper to Kennedy-Leigh A's west door still cross the plaza, along
its southern walkway instead of diagonally over the grass. If a plaza really is meant to be
crossed anywhere, list it in `walkable.ground_cover.bypass_areas` — those polygons are exempt
from the imagery decision.

```
python3 scripts/poster_walkable.py --name "Koret Plaza" --seed 31.90545,34.80315 \
    --limit 31.90470,34.80260,31.90585,34.80400 --min-width-m 7
```

Walkable ground is also bridged across small unmapped slivers (`params.gap_bridge_m`, 4 m) and a
crossing may start/end on ground that is not mapped as an area but has nothing blocking it
(`params.end_free_m`, 10 m) — walkway nodes sit on footway *lines*, not inside area polygons.
That allowance never applies to vegetation: a cut whose last metres are lawn is rejected.

### Named entrances (doors)

`config/overrides.json` → `entrances`: keyed by building id, each named point
(e.g. `kennedy-leigh-a.west`) becomes a graph node linked to the walkways around it and
**replaces** that building's automatic entrances. Routes then end at the real door, and the
destination pin marks the door the route used. Kennedy-Leigh A is set up this way: a door in the
middle of its west side (facing Koret Plaza, the usual way in) and one in the middle of its east
side (facing Brody Boulevard) — both placed from the user's description, measured on the poster
footprint's north-up rectangle (`scripts/` helpers). Tune with `params.door_link_radius_m` and
`params.max_door_links`.

```json
"entrances": {
  "kennedy-leigh-a": {
    "west": { "lat": 31.9053702, "lng": 34.8037918, "note": "middle of the side facing Koret Plaza" },
    "east": { "lat": 31.9054635, "lng": 34.8042629, "note": "middle of the side facing Brody Boulevard" }
  }
}
```

### Entrances: a destination can be entered from any side

Snapping a destination to its single nearest walkway node made routes walk *past* a
building to reach that node and then double back (Franklin Alper → Kennedy-Leigh A room 8
walked 269 m around the north side). `scripts/build_walkable.py` now gives every
destination the walkway nodes it can be entered from — every node within
`access_radius_m` (45 m) whose straight line to the building does not cross a hard blocker
(building, wall, fence, water, dense grove); legs under 12 m are always kept, since that is
a forecourt or a doorway. `public/data/destinations.json` carries them as
`nodes: [[node, leg_meters], ...]`, and the app routes source→node→…→node→destination,
picking the cheapest entrance for where you are standing (`shortestPathVia` in
`lib/routing.js`). Across all 702 building-to-building pairs on campus this is never worse
and 8 % shorter in total. `dest.node`/`node_dist_m` remain as the primary (nearest) entrance.

Tune it in `config/overrides.json` → `walkable`:

| Key | What it does |
|---|---|
| `params.max_shortcut_m` | longest straight cut added (default 140 m) |
| `params.off_path_penalty` | cost multiplier for off-path metres (default 1.25 = up to 25 % further off-path is still preferred) |
| `params.min_saving_m`, `params.min_saving_frac` | ignore cuts that save less than this |
| `params.obstacle_buffer_m` | safety margin kept around obstacles |
| `params.enabled` | `false` = build the graph without any cut-across (pure OSM) |
| `params.access_radius_m`, `params.max_access_nodes` | how far from a destination a walkway node may be to count as an entrance, and how many entrances to keep |
| `params.gap_bridge_m` | bridge unmapped slivers up to 2 x this between walkable polygons (before obstacles are cut out) |
| `params.end_free_m` | at the ends of a crossing, ground this close to a walkway node may be non-walkable as long as nothing blocks it |
| `osm_rules.walkable` / `osm_rules.obstacles` | which OSM tags count as ground / as barriers |
| `campus_boundary` | OSM way ids and/or polygons that bound the walkable campus |
| `include_areas` | **hand-traced walkable polygons** — `{name, kind, source, polygon: [[lat,lng], ...]}`, `kind` is `lawn`, `paved-area` or `open-ground` |
| `extra_obstacles` | hand-traced blockers — `{name, kind, polygon|line}` |
| `exclude_osm_ways`, `exclude_osm_names`, `remove_areas` | drop areas that imagery shows are *not* walkable (planted beds, gravel, private plots) |
| `ground_cover.bypass_areas` | walkable polygons that stay crossable although the imagery reads them as lawn (a plaza meant to be crossed anywhere) |

### Checking and tracing ground on imagery

`npm run dev`, then open **`/walkability`**. The page loads the campus on the **Esri World
Imagery** basemap (your browser can reach Esri; the offline data pipeline cannot), draws the
ground-cover decision as a tinted raster (green = crossable, red = grass/tree removed, grey =
buildings and other obstacles), the walkable areas (green outline), obstacles (red dashed) and
every shortcut edge (blue), and lets you trace corrections:

- *Add walkable area* → click the corners of a lawn/plaza → *Close polygon* → name it
  (e.g. "Koret Plaza"). It appears in the JSON box with `kind: lawn | paved-area | open-ground`.
- *Add obstacle* → same for fence/hedge/bed/grove rings.
- *Copy JSON* → paste into `config/overrides.json` → `walkable.include_areas` (walkable shapes)
  and `walkable.extra_obstacles` (obstacles) → `npm run data:build`.

#### Reading imagery and drafting areas

```
# tiles + metadata downloaded outside this repo (the pipeline cannot reach Esri)
python3 scripts/tile_slice.py data/imagery/campus-grid-z19.json \
    --box 31.9050,34.8039,31.9073,34.8052 --out data/_imagery --name koret    # readable crops
python3 scripts/imagery_groundcover.py data/imagery/campus-grid-z19.json       # ground cover
python3 scripts/imagery_classify.py data/imagery/campus-grid-z19.json          # draft areas
```

`tile_slice.py` georeferences a tile mosaic from the metadata alone (Web Mercator,
`x = floor((lng+180)/360·2^z)`), prints metre-per-pixel and cross-checks it against the
declared bbox, and cuts boxes/grids that are named by their centre coordinates — this is how
imagery gets *read*.

`imagery_groundcover.py` is the classifier the router actually uses (described under *Ground
cover from aerial imagery* above).

`imagery_classify.py` is an older, unsupervised draft: it resamples the mosaic at 0.5 m/px, fits
a diagonal Gaussian classifier on OSM seeds (grass/park = open ground, buildings = built, road
lines = paved) over (L, a, b, texture), reports hold-out accuracy, cleans the label raster,
subtracts obstacles and writes `data/imagery-draft.json` + `.geojson` + a review PNG. On this
campus its hold-out accuracy sits around 0.66 — because the OSM seeds encode exactly the wrong
answer for park polygons — so treat it as a starting point for hand tracing, not as data. Copy
`data/imagery-draft.json` to `public/data/` and the draft shows up on `/walkability` as dashed
cyan polygons, ready to accept, trim or discard.

Aerial-imagery notes for the Esri tiles (World Imagery, Vantor/Vivid Advanced): z19 is about
0.25 m per pixel at this latitude, so a school building, a hedge line or a paved path is
unmistakable; tree canopies hide the ground under them (treat groves as obstacles) and shadows
make dark grass look like dirt. `data/walkable-areas.json` and `data/walkable-edges.json` list
every area and every added edge with its saving, for review; `data/_walkable-mask.png` is a
debug render (green = walkable) that is not committed.


### Location

The position shown on the map is the **GPS fix, and only that**: the app asks the browser for
geolocation when you press the location button, keeps watching while tracking is on, and re-plans
the route when you move (`REROUTE_OFF_M` / `MOVE_REPLAN_M` in `components/Navigator.tsx`). Tapping
the map does nothing on the main page — it cannot set a position, so a route always starts from a
real fix.

`/click` is the same navigator with tap-to-set-location turned on: tapping the map puts "my
location" at that point (no fix needed). It exists for testing on a desktop and for
demonstrations, and it is the only route where the tap handler is wired:

```
components/Navigator.tsx    the app; `tapToSet` decides whether a tap may set the position
app/page.tsx                /        -> <Navigator tapToSet={false} />
app/click/page.tsx          /click   -> <Navigator tapToSet />      (screen note says "test mode")
```

`components/CampusMap.tsx` takes `onMapTap` as an optional prop and only binds the map click
listener when it is given, so a page that does not pass it cannot be moved by tapping.
`tests/location-mode.test.mjs` guards all of the above.

### Hebrew names for buildings and rooms

`config/rooms.json` is the hierarchy (buildings and rooms) and the single place where the
Hebrew names live: `name_he` on a building or a room, plus `name_he_aliases` for the names
people still use for the same place. The pipeline carries them into `destinations.json`
(`name_he`, `building_he`, `search_aliases`), so they are both displayed in Hebrew mode and
searchable. The Google My Maps placemark name is only a **fallback**: it is often the
department rather than the building ("בעלי חיים", "הדסה", "פיטוטרון"), so where a Hebrew
name is set here it wins, and the placemark name belongs in `name_he_aliases` if it is still
useful.

```json
{
  "id": "kennedy-leigh-c",
  "name_en": "Kennedy-Leigh C",
  "name_he": "קנדי לי ג׳",
  "name_he_aliases": ["קנדי לי סמית", "סמית"],
  "rooms": [
    { "name_en": "Shelter 115", "name_he": "מקלט 115", "room": "115", "kind": "classroom" }
  ]
}
```

The names follow the faculty's Hebrew room list (building + room, e.g. `אריוביץ ב׳ קרקע ומים מעבדה 4`,
`קנדי לי ב׳ ספרייה 101`, `בניין מעבדות הוראה קומת כניסה מעבדה 11`). Notes:

- Where the Hebrew list gives only a number for a room (`פרנקלין אלפר 1`, `קנדי לי א׳ 8`), the
  Hebrew name is that number and the English name keeps the type word from the poster legend
  (`Classroom 1`). Rooms are never routed inside a building — a room search routes to its building.
- Department words that are not part of the room name are aliases: `יק״א ביוטכנולוגיה מעבדה 14` is
  stored as room `מעבדה 14` with the alias `ביוטכנולוגיה`; `אריוביץ ב׳ אגרואקולוגיה מעבדה 3` is
  `מעבדה 3` with the alias `אגרואקולוגיה` (so a search for the room number stays unambiguous).
- Aliases are inherited by the rooms of a building: `הדסה` finds Plant Institute H and its rooms.
- `tests/hebrew-names.test.mjs` holds the official list as a regression set: every line must find
  its destination.

## Search

Search matches building names, room names, room numbers and `search_aliases`, in Hebrew or
English. Words that say nothing about *where* a place is are **ignored** (`SEARCH_STOPWORDS` in
`lib/search.js`): `חדר`, `חדרים`, `החדר`, `כיתה`, `כיתות`, `room`, `classroom`, `class`. So
`חדר 8`, `כיתה 8`, `classroom 8` and `8` all find Classroom 8, `lubell 5` matches the room
number inside a building name, and a query consisting only of stopwords (`חדר`) shows the
default list instead of hiding everything that is not literally called that — places actually
named with a stopword (`חדר סמינרים בעלי חיים`) are still found by their other words.
Multi-word queries match token by token (each token may hit a different field) and the whole
phrase ranks highest. Add a word to `SEARCH_STOPWORDS` to extend the list.

## Project layout

```
app/                 Next.js App Router (layout, page, global CSS)
components/          CampusMap (Leaflet), RegisterSW
lib/routing.js       Dijkstra (binary heap), nearest node, off-route distance
lib/search.js        Bilingual search (niqqud-insensitive, prefix, room numbers, aliases)
public/              manifest, service worker, icons, north-up poster overlay, data/*.json
config/rooms.json    building/room hierarchy incl. the Hebrew names (see Hebrew names above)
config/overrides.json  manual corrections (see above)
app/click/           /click: same navigator with tap-to-set-location (testing/desktop only)
app/walkability/     /walkability review page: ground check + polygon tracing on Esri imagery
scripts/walkable.py  walkable-ground model: OSM pick, raster mask, shortcut search
scripts/build_walkable.py  stage 2 of the data pipeline (shortcuts + walkable.json)
scripts/tile_slice.py      georeference a tile mosaic and cut readable crops
scripts/imagery_groundcover.py  classify the imagery into paved / grass / tree (routing input)
scripts/imagery_classify.py  older OSM-seeded draft of walkable areas (reviewable only)
scripts/raster_png.py      tiny PNG reader/writer for the ground-cover rasters
scripts/             data pipeline (OCR, georeference, graph, overlay)
data/                intermediate outputs and OSM dumps
vendor/tessroot/     vendored Tesseract 5.5 with heb/eng/osd data (for the pipeline)
tests/               node:test unit tests for routing, search and ground cover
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
python3 scripts/imagery_groundcover.py data/imagery/campus-grid-z19.json  # needs the tile mosaic
npm run data:build                   # georeference + hierarchy + destinations + graph + overlay + walkable
                                     #   (ends with scripts/build_walkable.py: walkable ground +
                                     #    shortcut edges; skip that stage with --no-graph)
```

`npm run data:build` runs the Python pipeline, so it needs `numpy`, `opencv-python` and `Pillow`
(and `shapely` for the scripts that use it).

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
