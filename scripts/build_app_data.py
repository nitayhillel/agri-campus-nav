#!/usr/bin/env python3
"""Build app data: destinations, walkway graph, north-up poster overlay.

Destinations: each legend table row's background color is matched to the colored
building fills on the English-aligned map (same color = same building in the
poster's key). Position = fill centroid -> lat/lng via data/georef.json.
Config (config/overrides.json) can hide, rename, move, or add destinations,
and fix graph edges / block ways.

Outputs:
  data/destinations.json         destinations (with provenance + ambiguity flags)
  public/data/destinations.json  same, for the app
  public/data/graph.json         walkway graph (nodes [lat,lng], edges with meters)
  public/poster-northup.png      poster warped to north-up (for the map overlay)
  public/poster-northup-he.png   Hebrew poster warped to north-up (same bounds)
  public/data/overlay.json       overlay bounds [[south,west],[north,east]]
"""
import os, json, math, heapq
from collections import defaultdict
import numpy as np
import cv2
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
PUB = os.path.join(ROOT, 'public')
os.makedirs(os.path.join(PUB, 'data'), exist_ok=True)
CONF = json.load(open(os.path.join(ROOT, 'config', 'overrides.json')))

geo = json.load(open(os.path.join(DATA, 'georef.json')))
M = np.array(geo['affine_px_to_lnglat'])  # [[lng row],[lat row]] x [x,y,1]


def px_to_ll(x, y):
    v = M @ np.array([x, y, 1.0])
    return float(v[1]), float(v[0])  # lat, lng


def haversine(a, b):
    R = 6371000.0
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(d))


def clean_ocr_name(raw):
    """Collapse OCR duplicates ("Kennedy-Leigh Kennedy-Leigh A A" -> "Kennedy-Leigh A")
    and drop 1-char noise tokens. Raw text is kept in name_en_raw for review."""
    toks = [t for t in raw.replace('\u2018', ' ').replace('\u2019', ' ').split() if len(t) > 1 or t.isdigit()]
    out = []
    for t in toks:
        if out and out[-1].lower() == t.lower():
            continue
        out.append(t)
    # phrase repeated twice: "A B A B" -> "A B"
    n = len(out)
    for k in range(n // 2, 0, -1):
        if n >= 2 * k and [x.lower() for x in out[:k]] == [x.lower() for x in out[k:2 * k]]:
            out = out[:k] + out[2 * k:]
            break
    return ' '.join(out) or raw


# ---------- destinations from the building/room hierarchy ----------
# Routing goes to BUILDINGS only. Each room or unit is a search entry that routes to its building.
hier = json.load(open(os.path.join(DATA, 'hierarchy.json')))
dests = []
for bi, b in enumerate(hier['buildings']):
    if b['lat'] is None or b['lng'] is None:
        continue  # no location yet: listed in data/hierarchy.json, not routable
    conf = 'high' if b['location_source'] in ('kml', 'override') else 'low'
    he_name = b.get('name_he') or b['kml_name']      # config/rooms.json wins, placemark falls back
    he_aliases = list(b.get('name_he_aliases') or [])  # alternate Hebrew names stay searchable
    base = {
        'building_id': b['id'],
        'building_en': b['name_en'],
        'building_he': he_name,
        'name_he': he_name,
        'lat': b['lat'], 'lng': b['lng'],
        'source': b['location_source'],
        'confidence': conf,
        'ambiguous': b['location_source'] == 'kml-ambiguous',
        'hidden': False,
        'search_aliases': list(he_aliases),
    }
    rooms_here = [r for r in b['rooms'] if r.get('room')]
    dests.append({**base, 'id': f'b-{b["id"]}', 'kind': 'building', 'name_en': b['name_en'],
                  'name_en_raw': b['name_en'], 'rooms': [r['room'] for r in rooms_here]})
    for ri, r in enumerate(b['rooms']):
        dests.append({**base, 'id': f'r-{b["id"]}-{ri}', 'kind': 'room', 'name_en': r['name_en'],
                      'name_en_raw': r['name_en'], 'name_he': r.get('name_he'), 'rooms': [r['room']] if r.get('room') else [],
                      'search_aliases': he_aliases + list(r.get('name_he_aliases') or [])
                                        + list(r.get('search_aliases') or []),
                      'room_kind': r['kind']})

# a name that repeats (e.g. a building alias inherited by a room) is listed once
for d in dests:
    seen, uniq = set(), []
    for a in d.get('search_aliases') or []:
        if a and a not in seen:
            seen.add(a); uniq.append(a)
    d['search_aliases'] = uniq

# apply overrides
ov = CONF.get('destinations', {}).get('overrides', {})
for d in dests:
    o = ov.get(d['id'])
    if o:
        d.update({k: v for k, v in o.items() if v is not None})
        d['source'] = d['source'] + '+override'
for add in CONF.get('destinations', {}).get('add', []):
    add.setdefault('source', 'manual')
    add.setdefault('hidden', False)
    add.setdefault('search_aliases', [])
    add.setdefault('rooms', [])
    add.setdefault('name_he', None)
    add.setdefault('color', None)
    add.setdefault('ambiguous', False)
    dests.append(add)
dests = [d for d in dests if not d.get('hidden')]
json.dump(dests, open(os.path.join(DATA, 'destinations.json'), 'w'), ensure_ascii=False, indent=1)
json.dump(dests, open(os.path.join(PUB, 'data', 'destinations.json'), 'w'), ensure_ascii=False)
print('destinations:', len(dests), 'buildings:', sum(d['kind']=='building' for d in dests), 'ambiguous:', sum(d['ambiguous'] for d in dests))

# ---------- walkway graph ----------
core = json.load(open(os.path.join(DATA, 'osm-campus-core.json')))
BBOX = (31.8990, 34.7980, 31.9140, 34.8150)
WALK = {'footway', 'path', 'pedestrian', 'steps', 'living_street', 'service', 'residential',
        'track', 'cycleway', 'unclassified', 'tertiary', 'secondary', 'primary'}
block = set(CONF.get('graph', {}).get('block_ways', []))
node_key = {}
nodes = []
adj = defaultdict(list)


def nid(lat, lng):
    k = (round(lat, 6), round(lng, 6))
    if k not in node_key:
        node_key[k] = len(nodes)
        nodes.append([k[0], k[1]])
    return node_key[k]


for e in core['elements']:
    if e['type'] != 'way' or e['id'] in block:
        continue
    t = e.get('tags', {})
    if t.get('highway') not in WALK or not e.get('geometry'):
        continue
    if not all(BBOX[0] <= p['lat'] <= BBOX[2] and BBOX[1] <= p['lon'] <= BBOX[3] for p in e['geometry']):
        continue
    pts = [(p['lat'], p['lon']) for p in e['geometry']]
    for a, b in zip(pts, pts[1:]):
        ia, ib = nid(*a), nid(*b)
        if ia == ib:
            continue
        w = haversine(a, b)
        adj[ia].append((ib, w))
        adj[ib].append((ia, w))

for a, b in CONF.get('graph', {}).get('add_edges', []):
    ia, ib = nid(*a), nid(*b)
    w = haversine(a, b)
    adj[ia].append((ib, w))
    adj[ib].append((ia, w))

# connect each destination to its nearest graph node
for d in dests:
    if not nodes:
        break
    best = min(range(len(nodes)), key=lambda i: haversine((d['lat'], d['lng']), tuple(nodes[i])))
    dist = haversine((d['lat'], d['lng']), tuple(nodes[best]))
    d['node'] = best
    d['node_dist_m'] = round(dist, 1)
    if dist > 60:
        d['flag'] = 'far-from-walkway'

# keep only the largest connected component (so routing never fails for an isolated piece)
seen = [False] * len(nodes)
comps = []
for s in range(len(nodes)):
    if seen[s] or not adj[s]:
        continue
    stack, comp = [s], []
    seen[s] = True
    while stack:
        u = stack.pop()
        comp.append(u)
        for v, _ in adj[u]:
            if not seen[v]:
                seen[v] = True
                stack.append(v)
    comps.append(comp)
comps.sort(key=len, reverse=True)
main = set(comps[0]) if comps else set()
print('graph nodes:', len(nodes), 'components:', len(comps), 'main component:', len(main))
remap = {old: new for new, old in enumerate(sorted(main))}
out_nodes = [nodes[o] for o in sorted(main)]
out_edges = []
for u in sorted(main):
    for v, w in adj[u]:
        if v in remap and u < v:
            out_edges.append([remap[u], remap[v], round(w, 1)])
for d in dests:
    if 'node' in d:
        d['node'] = remap.get(d['node'], None)
        if d['node'] is None:
            d['flag'] = 'not-in-main-component'
dests = [d for d in dests if d.get('node') is not None]
json.dump(dests, open(os.path.join(DATA, 'destinations.json'), 'w'), ensure_ascii=False, indent=1)
json.dump(dests, open(os.path.join(PUB, 'data', 'destinations.json'), 'w'), ensure_ascii=False)
json.dump({'nodes': out_nodes, 'edges': out_edges},
          open(os.path.join(PUB, 'data', 'graph.json'), 'w'), separators=(',', ':'))
print('graph kept nodes:', len(out_nodes), 'edges:', len(out_edges), 'destinations routable:', len(dests))

# ---------- north-up poster overlays (English + Hebrew) ----------
# Both posters share the same pixel geometry (the English one was warped into
# Hebrew pixel space by compare_layouts.py), so one georeference serves both.
OVERLAY_SOURCES = [
    ('map-eng-2015-aligned.png', 'poster-northup.png'),
    ('map-heb-2015.png', 'poster-northup-he.png'),
]
_sizes = set()
for _s, _o in OVERLAY_SOURCES:
    _im = cv2.imread(os.path.join(DATA, _s), cv2.IMREAD_COLOR)
    if _im is None:
        raise SystemExit(f'missing overlay source: {_s}')
    _sizes.add(_im.shape[:2])
if len(_sizes) != 1:
    raise SystemExit(f'overlay sources have different geometries: {_sizes}; re-align before warping')
PH, PW = _sizes.pop()
corners = [px_to_ll(0, 0), px_to_ll(PW, 0), px_to_ll(0, PH), px_to_ll(PW, PH)]
south = min(c[0] for c in corners); north = max(c[0] for c in corners)
west = min(c[1] for c in corners); east = max(c[1] for c in corners)
OUT_W = 2400
lat_span = north - south
lng_span = east - west
OUT_H = int(OUT_W * (lat_span / lng_span) * math.cos(math.radians((south + north) / 2)) * 1.0)
OUT_H = max(200, min(OUT_H, 4000))
# output pixel (u,v): lng = west + u/OUT_W*lng_span ; lat = north - v/OUT_H*lat_span
Ainv = np.linalg.inv(M[:, :2])
lng_grid = west + (np.arange(OUT_W) + 0.5) / OUT_W * lng_span
lat_grid = north - (np.arange(OUT_H) + 0.5) / OUT_H * lat_span
LNG, LAT = np.meshgrid(lng_grid, lat_grid)
rhs = np.stack([LNG - M[0, 2], LAT - M[1, 2]], 0)
xy = np.einsum('ij,jhw->ihw', Ainv, rhs)
mapx = xy[0].astype(np.float32)
mapy = xy[1].astype(np.float32)
alpha = cv2.remap(np.full((PH, PW), 255, np.uint8), mapx, mapy, cv2.INTER_NEAREST,
                  borderMode=cv2.BORDER_CONSTANT, borderValue=0)
for src_name, out_name in OVERLAY_SOURCES:
    poster = cv2.imread(os.path.join(DATA, src_name), cv2.IMREAD_COLOR)
    warped = cv2.remap(poster, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                       borderValue=(255, 255, 255))
    rgba = cv2.cvtColor(warped, cv2.COLOR_BGR2RGBA)
    rgba[:, :, 3] = alpha
    Image.fromarray(rgba).save(os.path.join(PUB, out_name), optimize=True)
    print('overlay', out_name, OUT_W, 'x', OUT_H)
json.dump({'bounds': [[south, west], [north, east]]},
          open(os.path.join(PUB, 'data', 'overlay.json'), 'w'))
print('bounds', [[round(south, 6), round(west, 6)], [round(north, 6), round(east, 6)]])
