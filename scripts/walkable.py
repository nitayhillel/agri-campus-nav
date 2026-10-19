#!/usr/bin/env python3
"""Walkable-ground model for the campus routing graph.

The walkway graph built from OSM only contains mapped ways (footways, roads,
steps). Real campuses also have ground you are *allowed* to cross anywhere:
lawns, plazas, paved courtyards. This module turns a set of polygons
("walkable areas", minus obstacles such as buildings, walls, hedges, water,
planted beds and dense tree groves) into a raster mask, and can then answer the
question "does this straight line stay on walkable ground?".

`build_walkable.py` uses it to add *shortcut edges* to public/data/graph.json:
an edge between two existing graph nodes whose straight line stays on walkable
ground, priced with an off-path penalty so that a mapped walkway is still
preferred when the two options are similar.

Everything here works in a local equirectangular metric frame centred on the
campus (metres east / metres north). Accurate to well under a metre over the
precinct, and it keeps the raster indices trivial.
"""
import json
import math
import os

import numpy as np
import cv2

# Local projection frame (same centre the rest of the pipeline uses).
LAT0 = 31.906
LON0 = 34.806
MLAT = 111320.0
MLON = 111320.0 * math.cos(math.radians(LAT0))


def to_xy(lat, lng):
    """(lat, lng) -> metres (east, north) in the local frame."""
    return ((lng - LON0) * MLON, (lat - LAT0) * MLAT)


def to_ll(x, y):
    """metres (east, north) in the local frame -> (lat, lng)."""
    return (y / MLAT + LAT0, x / MLON + LON0)


def haversine(a, b):
    R = 6371000.0
    la1, lo1 = math.radians(a[0]), math.radians(a[1])
    la2, lo2 = math.radians(b[0]), math.radians(b[1])
    d = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(d))


# ---------------------------------------------------------------- OSM extract

# Default tag rules. Kept as strings so they can be overridden from
# config/overrides.json without touching code.
DEFAULT_WALKABLE_RULES = [
    'leisure=park', 'leisure=common', 'leisure=recreation_ground',
    'landuse=grass', 'landuse=village_green', 'landuse=recreation_ground',
    'highway=pedestrian', 'highway=footway:area', 'highway=living_street:area',
    'area=yes+surface=paving_stones', 'area=yes+surface=grass',
]
DEFAULT_OBSTACLE_RULES = [
    'building', 'barrier=wall', 'barrier=fence', 'barrier=hedge',
    'barrier=city_wall', 'barrier=retaining_wall', 'barrier=guard_rail',
    'natural=water', 'natural=wood', 'natural=scrub', 'natural=tree_row',
    'landuse=forest', 'landuse=plant_nursery',
    'leisure=swimming_pool', 'leisure=garden',
    'amenity=parking', 'amenity=parking_space',
    'man_made=bridge:railing', 'power=portal',
]


def _matches(tags, rule):
    """rule forms: 'key', 'key=value', 'key=value+key2=value2'."""
    for part in rule.split('+'):
        if '=' in part:
            k, v = part.split('=', 1)
            if tags.get(k) != v:
                return False
        else:
            if part not in tags:
                return False
    return True


def way_polygon(core, way_id):
    """Closed ring (list of [lat, lng]) of an OSM way in the dump, or None."""
    for el in core.get('elements', []):
        if el.get('type') == 'way' and el.get('id') == way_id and el.get('geometry'):
            pts = [[p['lat'], p['lon']] for p in el['geometry']]
            if len(pts) >= 4 and pts[0] == pts[-1]:
                return pts
            return None
    return None


def way_kind(tags):
    """Human-readable ground kind for a walkable polygon."""
    if tags.get('highway') in ('pedestrian', 'footway', 'living_street'):
        return 'paved-area'
    if tags.get('leisure') == 'park' or tags.get('landuse') in ('grass', 'village_green', 'recreation_ground'):
        return 'lawn'
    if tags.get('surface') == 'grass':
        return 'lawn'
    return 'open-ground'


def extract_osm(core, bbox_ll, walkable_rules, obstacle_rules, skip_ids=()):
    """Pull candidate walkable areas and obstacles out of the OSM dump.

    bbox_ll = (south, west, north, east). Only polygons whose centroid is inside
    are considered; each returned area carries its OSM way id and tags so the
    review page and the config can refer to them.

    skip_ids: ways to ignore entirely — the campus boundary polygon carries
    barrier=fence for its perimeter but is a precinct outline, not a barrier to
    be filled; passing its id keeps it out of the obstacle set.
    """
    skip_ids = set(skip_ids)
    s, w, n, e = bbox_ll
    walkable, obstacles = [], []
    for el in core.get('elements', []):
        if el.get('type') != 'way' or not el.get('geometry'):
            continue
        t = el.get('tags', {})
        if el['id'] in skip_ids or t.get('amenity') == 'university':
            continue
        pts = [(p['lat'], p['lon']) for p in el['geometry']]
        if len(pts) < 4 or pts[0] != pts[-1]:
            continue  # only closed polygons
        clat = sum(p[0] for p in pts) / len(pts)
        clng = sum(p[1] for p in pts) / len(pts)
        if not (s <= clat <= n and w <= clng <= e):
            continue
        rec = {'osm_id': el['id'], 'name': t.get('name') or t.get('name:en') or t.get('name:he'),
               'tags': {k: v for k, v in t.items() if k in
                        ('highway', 'leisure', 'landuse', 'natural', 'surface', 'barrier',
                         'building', 'amenity', 'area', 'name')},
               'polygon': [[round(la, 7), round(lo, 7)] for la, lo in pts]}
        if any(_matches(t, r) for r in obstacle_rules):
            if 'building' in t:
                rec['kind'] = 'building'
            else:
                rec['kind'] = (t.get('barrier') or t.get('natural') or t.get('landuse')
                               or t.get('leisure') or t.get('amenity') or 'obstacle')
            obstacles.append(rec)
        elif any(_matches(t, r) for r in walkable_rules):
            rec['kind'] = way_kind(t)
            walkable.append(rec)
    return walkable, obstacles


# -------------------------------------------------------------------- raster

class GroundMask:
    """Boolean raster of walkable ground, in the local metric frame."""

    def __init__(self, bbox_ll, px_per_m=1.0):
        self.s, self.w, self.n, self.e = bbox_ll
        x0, y0 = to_xy(self.s, self.w)     # south-west corner (metres)
        x1, y1 = to_xy(self.n, self.e)     # north-east corner
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.res = px_per_m
        self.cols = int(math.ceil((x1 - x0) * px_per_m)) + 1
        self.rows = int(math.ceil((y1 - y0) * px_per_m)) + 1
        self.mask = np.zeros((self.rows, self.cols), np.uint8)

    def px(self, lat, lng):
        """(lat, lng) -> (col, row) float pixel coordinates."""
        x, y = to_xy(lat, lng)
        return ((x - self.x0) * self.res, (self.y1 - y) * self.res)

    def fill_polygons(self, polygons):
        for poly in polygons:
            pts = np.array([self.px(la, lo) for la, lo in poly], np.float32)
            cv2.fillPoly(self.mask, [np.round(pts).astype(np.int32)], 255)

    def stroke_lines(self, lines, width_m):
        px_w = max(1, int(round(width_m * self.res)))
        for line in lines:
            pts = np.round(np.array([self.px(la, lo) for la, lo in line], np.float32)).astype(np.int32)
            cv2.polylines(self.mask, [pts], False, 255, px_w)

    def close_gaps(self, radius_m):
        """Bridge unmapped slivers between walkable polygons (morphological closing).

        Mapped ground often leaves a few metres between two polygons that are really
        the same pavement or lawn. Closing merges regions up to 2 x radius_m apart.
        Applied to the walkable mask *before* obstacles are subtracted, so a wall,
        fence or water body still cuts through afterwards.
        """
        r = int(round(radius_m * self.res))
        if r < 1:
            return
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        self.mask = cv2.morphologyEx(self.mask, cv2.MORPH_CLOSE, k)

    def subtract(self, other_mask, buffer_m=0.0):
        """Remove other_mask (dilated by buffer_m) from this mask."""
        m = other_mask
        if buffer_m > 0:
            k = int(round(buffer_m * self.res)) * 2 + 1
            m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        self.mask[m > 0] = 0

    def save_debug(self, path):
        """Green = walkable ground, red = obstacle ring around what was removed."""
        img = np.zeros((self.rows, self.cols, 3), np.uint8)
        img[:] = (40, 40, 40)
        img[self.mask > 0] = (80, 160, 80)
        cv2.imwrite(path, img)

    # ---- queries -----------------------------------------------------------

    def segments_ok(self, a_ll, b_ll, end_trim_m=2.0, chunk=4000,
                    free_mask=None, end_free_m=0.0):
        """Vectorised test: for each (a, b) pair, is the whole segment walkable?

        a_ll, b_ll: sequences of (lat, lng). Returns a boolean numpy array.
        The first/last `end_trim_m` are ignored so that a node sitting exactly
        on the rim of a polygon still connects to it.

        free_mask + end_free_m: within `end_free_m` of either end, ground that is
        not walkable *but is free of hard blockers* (no building, wall, fence,
        water) is accepted too. Graph nodes sit on footway lines, which are not
        area polygons, so the first few metres of a legitimate crossing can fall
        outside every walkable area.
        """
        n = len(a_ll)
        out = np.zeros(n, bool)
        if n == 0:
            return out
        A = np.array([self.px(*p) for p in a_ll], np.float64)
        B = np.array([self.px(*p) for p in b_ll], np.float64)
        # Points outside the raster must not snap to the border pixels.
        inside = ((A[:, 0] >= 0) & (A[:, 0] <= self.cols - 1) & (A[:, 1] >= 0) & (A[:, 1] <= self.rows - 1)
                  & (B[:, 0] >= 0) & (B[:, 0] <= self.cols - 1) & (B[:, 1] >= 0) & (B[:, 1] <= self.rows - 1))
        A[~inside] = 0
        B[~inside] = 0
        for start in range(0, n, chunk):
            sl = slice(start, min(start + chunk, n))
            aa, bb = A[sl], B[sl]
            d = np.hypot(bb[:, 0] - aa[:, 0], bb[:, 1] - aa[:, 1])      # pixels = metres/res
            steps = np.maximum(1, np.ceil(d * self.res)).astype(int)     # ~1 sample per raster cell
            t0 = np.minimum(end_trim_m * self.res / np.maximum(d, 1e-9), 0.5)
            k = np.arange(int(steps.max()) + 1)[None, :]
            frac = np.clip(t0[:, None] + (1.0 - 2.0 * t0[:, None]) * k / np.maximum(steps[:, None], 1), 0, 1)
            xs = aa[:, 0:1] + (bb[:, 0:1] - aa[:, 0:1]) * frac
            ys = aa[:, 1:2] + (bb[:, 1:2] - aa[:, 1:2]) * frac
            valid = k <= steps[:, None]
            cols = np.clip(np.round(xs).astype(np.int64), 0, self.cols - 1)
            rows = np.clip(np.round(ys).astype(np.int64), 0, self.rows - 1)
            ok = self.mask[rows, cols] > 0
            if free_mask is not None and end_free_m > 0:
                near_end = np.minimum(frac, 1.0 - frac) * d[:, None] <= end_free_m
                free_ok = free_mask.mask[rows, cols] > 0
                ok = ok | (near_end & free_ok)
            out[sl] = np.all(np.where(valid, ok, True), axis=1) & inside[sl]
        return out


# ------------------------------------------------------------- ground cover

GROUNDCOVER_CLASSES = {0: 'other', 1: 'paved', 2: 'grass', 3: 'tree'}
_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def load_ground_cover(meta_path=None):
    """Read data/imagery-groundcover.json + .png into a class raster.

    Returns None when the classifier has not been run (so the pipeline still
    works OSM-only). Import is local because this module is also used by scripts
    that never touch imagery.
    """
    meta_path = meta_path or os.path.join(_ROOT, 'data', 'imagery-groundcover.json')
    if not os.path.exists(meta_path):
        return None
    with open(meta_path) as fh:
        meta = json.load(fh)
    from raster_png import read_gray_png          # noqa: WPS433 (local by design)
    raster = read_gray_png(os.path.join(os.path.dirname(meta_path), 'imagery-groundcover.png'))
    if raster.shape != (meta['height'], meta['width']):
        raise SystemExit(f'ground-cover raster is {raster.shape}, metadata says '
                         f'{(meta["height"], meta["width"])}')
    return {'classes': raster, 'meta': meta}


class VegetationMask:
    """Vegetated ground (grass, tree) in the same frame as a GroundMask.

    Built from the imagery classifier's class raster, then carved by the mapped
    walkway network: a path is 2-3 m wide and the graph runs down its middle, so
    vegetation within the configured path half-width of a walkway is pavement in reality.
    """

    def __init__(self, cover, ground, px_per_m, remove=('grass', 'tree')):
        meta = cover['meta']
        if (ground.cols, ground.rows) != (meta['width'], meta['height']):
            raise SystemExit(f'ground-cover raster {meta["width"]}x{meta["height"]} does not '
                             f'cover the walkability raster {ground.cols}x{ground.rows}')
        want = {k for k, name in GROUNDCOVER_CLASSES.items() if name in set(remove)}
        self.mask = np.where(np.isin(cover['classes'], sorted(want)), 255, 0).astype(np.uint8)
        self.raw = self.mask.copy()      # before walkways are carved: what the imagery says
        self.px_per_m = px_per_m
        self.meta = meta
        # Frame of the raster this mask lives in (same as the GroundMask it was made for).
        self.x0 = ground.x0
        self.y1 = ground.y1
        self.res = ground.res

    def carve(self, lines_ll, width_m):
        """Clear mapped walkways (list of [lat, lng] polylines) out of the mask."""
        if not lines_ll or width_m <= 0:
            return
        k = max(1, int(round(width_m * self.px_per_m))) * 2 + 1
        cleared = np.zeros_like(self.mask)
        # The masks share the GroundMask frame, so convert with the same helper.
        for line in lines_ll:
            pts = np.round(np.array(line, np.float32)).astype(np.int32)
            if len(pts) >= 2:
                cv2.polylines(cleared, [pts], False, 255, k)
        self.mask[cleared > 0] = 0

    def length_along(self, a_ll, b_ll, chunk=4000, near_a_m=None):
        """Metres of each segment that run over vegetation.

        near_a_m: only count the part within this many metres of the `a` end —
        used to allow lawn right next to a building (its garden/forecourt) but
        not a lawn somewhere on the way there.
        """
        n = len(a_ll)
        out = np.zeros(n, np.float64)
        if n == 0:
            return out
        A = np.array([raster_mask_xy(self, p) for p in a_ll], np.float64)
        B = np.array([raster_mask_xy(self, p) for p in b_ll], np.float64)
        for start in range(0, n, chunk):
            sl = slice(start, min(start + chunk, n))
            aa, bb = A[sl], B[sl]
            d = np.hypot(bb[:, 0] - aa[:, 0], bb[:, 1] - aa[:, 1])
            steps = np.maximum(1, np.ceil(d)).astype(int)
            k = np.arange(int(steps.max()) + 1)[None, :]
            frac = np.clip(k / np.maximum(steps[:, None], 1), 0, 1)
            xs = aa[:, 0:1] + (bb[:, 0:1] - aa[:, 0:1]) * frac
            ys = aa[:, 1:2] + (bb[:, 1:2] - aa[:, 1:2]) * frac
            valid = k <= steps[:, None]
            cols = np.clip(np.round(xs).astype(np.int64), 0, self.mask.shape[1] - 1)
            rows = np.clip(np.round(ys).astype(np.int64), 0, self.mask.shape[0] - 1)
            hit = (self.mask[rows, cols] > 0) & valid
            if near_a_m is not None:
                hit = hit & (frac * d[:, None] <= near_a_m)
            out[sl] = hit.sum(axis=1) * (d * self.px_per_m / np.maximum(steps, 1))
        return out


def raster_mask_xy(raster_mask, latlng):
    """(lat, lng) -> (col, row) in a GroundMask raster."""
    lat, lng = latlng
    x, y = to_xy(lat, lng)
    return ((x - raster_mask.x0) * raster_mask.res, (raster_mask.y1 - y) * raster_mask.res)


# ------------------------------------------------------- destination access

# Obstacle kinds that must never be crossed by the straight leg from a walkway
# node to a building: you cannot walk through a wall, a fence or a pond.
HARD_BLOCK_KINDS = {'building', 'wall', 'fence', 'hedge', 'city_wall', 'retaining_wall',
                    'guard_rail', 'water', 'swimming_pool', 'water_park', 'roof', 'sty',
                    'train_station', 'bridge:railing', 'tree_row',
                    'wood', 'forest', 'plant_nursery', 'obstacle'}


def access_nodes(nodes_ll, dest_ll, free_mask, radius_m=45.0, max_nodes=6,
                 end_trim_m=6.0, hard_min_leg_m=12.0, veg_mask=None, veg_allow_m=0.0):
    """Walkway nodes a destination can be entered from.

    Candidates are all graph nodes within radius_m whose straight line to the
    destination does not cross a hard blocker (building, wall, fence, water) —
    the last `end_trim_m` metres are ignored because the destination point sits
    on or inside its own building. Legs this short (< hard_min_leg_m) are kept
    whatever they cross: that is a forecourt/doorway hop.

    veg_mask / veg_allow_m: the leg may run over at most this many metres of
    grass/tree (the last few metres up to a door are usually lawn). 0 means the
    whole approach has to be paved.

    Returns [[node, leg_meters], ...] sorted by leg, closest first.
    """
    dl, dg = dest_ll
    cands = []
    for i, n in enumerate(nodes_ll):
        d = haversine((dl, dg), tuple(n))
        if d <= radius_m:
            cands.append((i, d, n))
    if not cands:
        best = min(range(len(nodes_ll)), key=lambda i: haversine((dl, dg), tuple(nodes_ll[i])))
        return [[best, round(haversine((dl, dg), tuple(nodes_ll[best])), 1)]]
    cands.sort(key=lambda c: c[1])
    shorts = [c for c in cands if c[1] < hard_min_leg_m]
    longs = [c for c in cands if c[1] >= hard_min_leg_m]
    if longs:
        ok = free_mask.segments_ok([(dl, dg)] * len(longs), [tuple(c[2]) for c in longs],
                                   end_trim_m=end_trim_m)
        keep = shorts + [c for c, good in zip(longs, ok) if good]
    else:
        keep = shorts
    if veg_mask is not None:
        over = veg_mask.length_along([(dl, dg)] * len(keep), [tuple(c[2]) for c in keep])
        keep = [c for c, o in zip(keep, over) if o <= veg_allow_m or c[1] < hard_min_leg_m]
    keep.sort(key=lambda c: c[1])
    if not keep:                     # nothing connects cleanly: keep the nearest node
        keep = cands[:1]
    return [[int(i), round(float(d), 1)] for i, d, _n in keep[:max_nodes]]


# -------------------------------------------------------------- graph search

def build_adjacency(nodes, edges):
    adj = [[] for _ in nodes]
    for e in edges:
        a, b, m = e[0], e[1], e[2]
        c = e[3] if len(e) > 3 else m
        adj[a].append((b, m, c))
        adj[b].append((a, m, c))
    return adj


def bounded_dijkstra(adj, src, cutoff):
    """Shortest *cost* from src, stopping at `cutoff` metres. Cost -> distance."""
    import heapq
    dist = {src: 0.0}
    heap = [(0.0, src)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > cutoff or d > dist.get(u, float('inf')):
            continue
        for v, _m, c in adj[u]:
            nd = d + c
            if nd <= cutoff and nd < dist.get(v, float('inf')) - 1e-9:
                dist[v] = nd
                heapq.heappush(heap, (nd, v))
    return dist


def find_shortcuts(nodes_ll, edges, ground, params, free_mask=None):
    """Candidate shortcut edges across walkable ground.

    Returns a list of dicts: {a, b, meters, cost, saving} where `saving` is how
    much the local route improves (metres of cost) versus the current network.
    """
    max_len = float(params['max_shortcut_m'])
    penalty = float(params['off_path_penalty'])
    min_saving = float(params['min_saving_m'])
    min_frac = float(params.get('min_saving_frac', 0.0))
    max_per_node = int(params.get('max_edges_per_node', 8))
    end_trim = float(params.get('end_trim_m', 2.0))

    adj = build_adjacency(nodes_ll, edges)
    have = set()
    for e in edges:
        have.add((min(e[0], e[1]), max(e[0], e[1])))

    # spatial buckets over graph nodes (cell = max_len, so only 3x3 cells matter)
    cell = max_len / MLAT * 1.0  # degrees latitude per cell
    cell_lng = cell / math.cos(math.radians(LAT0))
    buckets = {}
    for i, (la, lo) in enumerate(nodes_ll):
        buckets.setdefault((int(la // cell), int(lo // cell_lng)), []).append(i)

    pairs = []
    for (bi, bj), idxs in buckets.items():
        near = []
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                near.extend(buckets.get((bi + di, bj + dj), []))
        near = np.array(near, np.int64)
        if near.size == 0:
            continue
        la = np.array([nodes_ll[i][0] for i in near])
        lo = np.array([nodes_ll[i][1] for i in near])
        for i in idxs:
            la_i, lo_i = nodes_ll[i]
            dx = (lo - lo_i) * MLON
            dy = (la - la_i) * MLAT
            d = np.hypot(dx, dy)
            sel = (d <= max_len) & (near > i)
            for j in near[sel]:
                pairs.append((i, int(j), float(d[near == j][0])))
    if not pairs:
        return []

    a_ll = [nodes_ll[i] for i, _j, _d in pairs]
    b_ll = [nodes_ll[j] for _i, j, _d in pairs]
    ok = ground.segments_ok(a_ll, b_ll, end_trim_m=end_trim,
                            free_mask=free_mask, end_free_m=float(params.get('end_free_m', 0.0)))
    pairs = [p for p, keep in zip(pairs, ok) if keep]

    cutoff = max_len * penalty + min_saving + 1.0
    cache = {}
    cands = []
    for i, j, d in pairs:
        if (i, j) in have:
            continue
        if i not in cache:
            cache[i] = bounded_dijkstra(adj, i, cutoff)
        gd = cache[i].get(j)
        cost = d * penalty
        connector = gd is None           # nothing within the search radius: a new link
        if connector:
            gd = cutoff                 # conservative lower bound on the gain
        need = max(min_saving, min_frac * gd)
        if gd - cost >= need:
            cands.append({'a': i, 'b': j, 'meters': round(d, 1), 'cost': round(cost, 1),
                          'saving': round(gd - cost, 1), 'connector': connector})
    cands.sort(key=lambda c: -c['saving'])

    # keep the most valuable shortcuts, but cap how many meet at one node
    deg = {}
    kept = []
    for c in cands:
        if deg.get(c['a'], 0) >= max_per_node or deg.get(c['b'], 0) >= max_per_node:
            continue
        deg[c['a']] = deg.get(c['a'], 0) + 1
        deg[c['b']] = deg.get(c['b'], 0) + 1
        kept.append(c)
    return kept
