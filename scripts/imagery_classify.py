#!/usr/bin/env python3
"""Draft walkable ground from aerial imagery (unsupervised, reviewable).

The data pipeline has no route to Esri, so imagery must arrive as a downloaded
tile mosaic (see scripts/tile_slice.py for the metadata format). This script
turns that mosaic into a *draft* set of walkable-ground polygons for the campus:

  1. Everything is resampled into the local metric frame at ~0.5 m per pixel
     inside the faculty precinct.
  2. Features per pixel: CIE-Lab colour, local texture (grey-level std), and
     distance to the nearest building.
  3. Seeds come from OSM objects whose ground truth is fairly safe (lawn/park
     polygons = open ground, building footprints = built, road centre lines =
     paved). A diagonal Gaussian classifier fitted on those seeds labels every
     pixel (L, a, b, texture -> class).
  4. The label raster is cleaned (morphology, blobs below --min-area dropped),
     clipped to the campus boundary, and obstacles (buildings, walls, water,
     pools, parking, OSM forest/scrub) are subtracted with a buffer.
  5. Contours become polygons -> a draft JSON + GeoJSON and a green/red review
     PNG. Nothing is fed into the routing graph automatically: the draft is
     reviewed on /walkability (or by eye) and the accepted shapes are pasted
     into config/overrides.json -> walkable.include_areas.

Hold-out accuracy of the seed classifier is printed; below ~85% the imagery and
the OSM seeds disagree too much for the draft to be trustworthy (season, mowing,
shadows, different vegetation) and the areas need tracing by hand instead.

Usage:
  python3 scripts/imagery_classify.py data/imagery/campus-grid-z19.json \
      [--zone name] [--out data/imagery-draft.json] [--review-png data/_imagery-draft.png]
"""
import argparse
import json
import math
import os
import sys

import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, HERE)

from walkable import to_xy, to_ll, way_polygon, DEFAULT_WALKABLE_RULES, DEFAULT_OBSTACLE_RULES  # noqa: E402
from tile_slice import Mosaic  # noqa: E402

OUT_PX_M = 0.5          # working resolution of the classification raster
LABELS = {0: 'other', 1: 'open-ground', 2: 'paved', 3: 'built'}


def load_conf():
    with open(os.path.join(ROOT, 'config', 'overrides.json')) as fh:
        return json.load(fh)


def sample_ring(mask, poly_xy, value, thickness=1):
    cv2.fillPoly(mask, [np.round(np.array(poly_xy, np.float32)).astype(np.int32)], value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('metadata')
    ap.add_argument('--zone', default=None)
    ap.add_argument('--out', default=os.path.join(ROOT, 'data', 'imagery-draft.json'))
    ap.add_argument('--review-png', default=os.path.join(ROOT, 'data', '_imagery-draft.png'))
    ap.add_argument('--min-area-m2', type=float, default=80.0)
    ap.add_argument('--seed-thin', type=int, default=4, help='use every Nth seed pixel')
    args = ap.parse_args()

    conf = load_conf()
    wconf = conf.get('walkable', {})
    params = {'bbox': [31.9022876, 34.7967593, 31.9083710, 34.8068925],
              'obstacle_buffer_m': 1.0}
    params.update({k: v for k, v in wconf.get('params', {}).items() if not k.startswith('_')})
    bbox = params['bbox']

    meta = json.load(open(args.metadata))
    zones = meta['zones'] if isinstance(meta, dict) else meta
    zone = next((z for z in zones if args.zone is None or z['name'] == args.zone), None)
    if zone is None:
        raise SystemExit('zone not found')
    mos = Mosaic(zone, os.path.join(os.path.dirname(os.path.abspath(args.metadata)), zone['file']))

    core = json.load(open(os.path.join(ROOT, 'data', 'osm-campus-core.json')))
    boundary_conf = wconf.get('campus_boundary', {'osm_way_ids': [87092849]})
    skip_ids = set(boundary_conf.get('osm_way_ids', []))
    boundary_ll = []
    for wid in boundary_conf.get('osm_way_ids', []):
        poly = way_polygon(core, wid)
        if poly:
            boundary_ll.extend(poly)
    for p in boundary_conf.get('polygons', []):
        boundary_ll.extend(p)
    if not boundary_ll:
        raise SystemExit('no campus boundary polygons available')

    # ---- grid in the local metric frame ----------------------------------
    s, w, n, e = bbox
    x0, y0 = to_xy(s, w)
    x1, y1 = to_xy(n, e)
    cols = int(math.ceil((x1 - x0) / OUT_PX_M)) + 1
    rows = int(math.ceil((y1 - y0) / OUT_PX_M)) + 1

    def grid_xy(lat, lng):
        gx, gy = to_xy(lat, lng)
        return ((gx - x0) / OUT_PX_M, (y1 - gy) / OUT_PX_M)

    # ---- resample imagery into the grid ----------------------------------
    xs = x0 + (np.arange(cols) + 0.5) * OUT_PX_M
    ys = y1 - (np.arange(rows) + 0.5) * OUT_PX_M
    GX, GY = np.meshgrid(xs, ys)
    lats = GY / 111320.0 + 31.906
    lngs = GX / (111320.0 * math.cos(math.radians(31.906))) + 34.806
    px = np.zeros((rows, cols), np.float32)
    py = np.zeros((rows, cols), np.float32)
    px[:], py[:] = mos.px(lats, lngs)
    rgb = cv2.remap(np.array(mos.img)[:, :, ::-1], px, py, cv2.INTER_AREA,
                    borderMode=cv2.BORDER_REFLECT)
    lab = cv2.cvtColor(rgb, cv2.COLOR_BGR2LAB).astype(np.float32)
    grey = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY).astype(np.float32)
    texture = cv2.blur(grey * grey, (5, 5)) - cv2.blur(grey, (5, 5)) ** 2
    texture = np.sqrt(np.maximum(texture, 0))

    # ---- masks: campus, seeds, obstacles ---------------------------------
    campus = np.zeros((rows, cols), np.uint8)
    cv2.fillPoly(campus, [np.round(np.array([grid_xy(la, lo) for la, lo in boundary_ll], np.float32)).astype(np.int32)], 1)

    seeds = np.zeros((rows, cols), np.uint8)
    obst = np.zeros((rows, cols), np.uint8)
    counts = {1: 0, 2: 0, 3: 0}
    for el in core.get('elements', []):
        if el.get('type') != 'way' or not el.get('geometry'):
            continue
        t = el.get('tags', {})
        if el['id'] in skip_ids or t.get('amenity') == 'university':
            continue          # precinct outline, not a barrier
        pts = [(p['lat'], p['lon']) for p in el['geometry']]
        if len(pts) < 2:
            continue
        closed = len(pts) > 3 and pts[0] == pts[-1]
        ring = np.round(np.array([grid_xy(la, lo) for la, lo in pts], np.float32)).astype(np.int32)
        is_building = 'building' in t
        is_obstacle = any(_tag_match(t, r) for r in DEFAULT_OBSTACLE_RULES)
        is_lawn = t.get('leisure') in ('park', 'common', 'recreation_ground') or \
            t.get('landuse') in ('grass', 'meadow', 'village_green', 'recreation_ground')
        is_road = t.get('highway') in ('residential', 'service', 'tertiary', 'secondary',
                                       'primary', 'unclassified', 'pedestrian', 'footway', 'cycleway')
        if closed and is_building:
            cv2.fillPoly(obst, [ring], 1)
            seeds_outline = ring  # sample the inside as "built"
            cv2.fillPoly(seeds, [seeds_outline], 3)
        elif closed and is_obstacle:
            cv2.fillPoly(obst, [ring], 1)
        elif closed and is_lawn:
            cv2.fillPoly(seeds, [ring], 1)
        if is_road and len(ring) >= 2:
            cv2.polylines(seeds, [ring], closed, 2, max(1, int(2.0 / OUT_PX_M)))
    for k in (1, 2, 3):
        counts[k] = int(((seeds == k) & (campus > 0)).sum())
    print('seed pixels inside campus:', {LABELS[k]: v for k, v in counts.items()})
    if min(counts.values()) < 200:
        raise SystemExit('not enough seed pixels for every class — check the georeference / metadata')

    # obstacles block seeds too
    seeds[(obst > 0) & (seeds != 3)] = 0

    # ---- k-NN over (L, a, b, texture) ------------------------------------
    feats = np.dstack([lab, texture])
    feat_mean = feats.reshape(-1, feats.shape[2]).mean(0)
    feat_std = feats.reshape(-1, feats.shape[2]).std(0) + 1e-6
    feats = (feats - feat_mean) / feat_std

    rng = np.random.default_rng(7)
    train_x, train_y = [], []
    for k in (1, 2, 3):
        idx = np.argwhere(((seeds == k) & (campus > 0)))
        if len(idx) == 0:
            continue
        idx = idx[rng.permutation(len(idx))]
        take = idx[::max(1, args.seed_thin)][:4000]
        train_x.append(feats[take[:, 0], take[:, 1]])
        train_y.append(np.full(len(take), k, np.uint8))
    train_x = np.concatenate(train_x)
    train_y = np.concatenate(train_y)
    print('training seeds:', {LABELS[int(k)]: int((train_y == k).sum()) for k in (1, 2, 3)})

    # hold-out accuracy so the user knows whether to trust the draft
    perm = rng.permutation(len(train_x))
    hold, tr = perm[:len(perm) // 4], perm[len(perm) // 4:]
    stats = fit_gaussian(train_x[tr], train_y[tr])
    pred_hold = predict_gaussian(train_x[hold], stats)
    acc = float((pred_hold == train_y[hold]).mean())
    per_class = {}
    for k in (1, 2, 3):
        m = train_y[hold] == k
        if m.any():
            per_class[LABELS[k]] = round(float((pred_hold[m] == k).mean()), 3)
    print(f'seed classifier hold-out accuracy: {acc:.3f}  {per_class}')

    flat = feats.reshape(-1, feats.shape[2])
    labels = np.zeros(flat.shape[0], np.uint8)
    step = 200000
    for i in range(0, flat.shape[0], step):
        labels[i:i + step] = predict_gaussian(flat[i:i + step], stats)
    labels = labels.reshape(rows, cols)

    # ---- clean up ---------------------------------------------------------
    ground = np.where((labels == 1) & (campus > 0) & (obst == 0), 255, 0).astype(np.uint8)
    ground = cv2.morphologyEx(ground, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    ground = cv2.morphologyEx(ground, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    k = int(round(params['obstacle_buffer_m'] / OUT_PX_M)) * 2 + 1
    obst_buf = cv2.dilate(obst * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    ground[obst_buf > 0] = 0

    contours, _ = cv2.findContours(ground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    areas_out, geojson_features = [], []
    for c in contours:
        area_m2 = cv2.contourArea(c) * OUT_PX_M * OUT_PX_M
        if area_m2 < args.min_area_m2:
            continue
        approx = cv2.approxPolyDP(c, 2.0 / OUT_PX_M, True)   # 2 m tolerance
        ring = []
        for p in approx[:, 0, :]:
            lat, lng = to_ll(x0 + (float(p[0]) + 0.5) * OUT_PX_M, y1 - (float(p[1]) + 0.5) * OUT_PX_M)
            ring.append([round(lat, 7), round(lng, 7)])
        if len(ring) < 3:
            continue
        ring.append(ring[0])
        cx = float(np.mean([r[0] for r in ring[:-1]]))
        cy = float(np.mean([r[1] for r in ring[:-1]]))
        areas_out.append({'name': f'imagery draft {len(areas_out) + 1}', 'kind': 'open-ground',
                          'source': os.path.basename(args.metadata), 'polygon': ring,
                          'area_m2': round(area_m2), 'centre': [round(cx, 6), round(cy, 6)]})
        geojson_features.append({'type': 'Feature', 'properties': {'area_m2': round(area_m2)},
                                 'geometry': {'type': 'Polygon', 'coordinates': [[[lo, la] for la, lo in ring]]}})
    areas_out.sort(key=lambda a: -a['area_m2'])
    total = sum(a['area_m2'] for a in areas_out)
    print(f'draft areas: {len(areas_out)} polygons, {total} m2 (>= {args.min_area_m2:.0f} m2 each)')

    draft = {'meta': {'source': os.path.basename(args.metadata), 'zone': zone['name'],
                      'px_per_m': OUT_PX_M, 'seed_accuracy': round(acc, 3),
                      'seed_accuracy_per_class': per_class,
                      'seed_counts': {LABELS[k]: v for k, v in counts.items()}},
             'areas': areas_out}
    with open(args.out, 'w') as fh:
        json.dump(draft, fh, ensure_ascii=False, indent=1)
    gj = os.path.splitext(args.out)[0] + '.geojson'
    with open(gj, 'w') as fh:
        json.dump({'type': 'FeatureCollection', 'features': geojson_features}, fh, ensure_ascii=False)
    print('wrote', args.out, 'and', gj)

    # review PNG: imagery + green draft + red obstacles + campus outline
    png = cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB)
    png = cv2.addWeighted(png, 0.75, np.full_like(png, (40, 60, 40)), 0.25, 0)
    green = np.zeros_like(png); green[..., 1] = 255
    m = ground > 0
    png[m] = (0.5 * png[m] + 0.5 * green[m]).astype(np.uint8)
    red = np.zeros_like(png); red[..., 2] = 255
    ob = obst_buf > 0
    png[ob] = (0.6 * png[ob] + 0.4 * red[ob]).astype(np.uint8)
    cv2.imwrite(args.review_png, png[:, :, ::-1])
    print('wrote', args.review_png)


def fit_gaussian(x, y):
    """Per-class mean/std for a diagonal Gaussian classifier."""
    stats = {}
    for k in (1, 2, 3):
        xk = x[y == k]
        if len(xk) < 10:
            continue
        stats[int(k)] = (xk.mean(0), xk.std(0) + 1e-3, len(xk))
    return stats


def predict_gaussian(x, stats):
    scores = []
    for k, (mu, sd, n) in stats.items():
        ll = -0.5 * np.sum(((x - mu) / sd) ** 2, axis=1) - np.sum(np.log(sd)) + np.log(n)
        scores.append(ll)
    return np.argmax(np.stack(scores, 1), 1).astype(np.uint8) + 1


def _tag_match(tags, rule):
    for part in rule.split('+'):
        if '=' in part:
            k, v = part.split('=', 1)
            if tags.get(k) != v:
                return False
        elif part not in tags:
            return False
    return True


if __name__ == '__main__':
    main()
