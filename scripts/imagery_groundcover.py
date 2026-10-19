#!/usr/bin/env python3
"""Classify campus ground cover from the aerial-imagery mosaic.

OSM's park/lawn polygons say what a piece of land *is*, not whether you may
walk across it. The imagery says which of it is pavement and which is lawn,
planting bed or tree canopy — and on this campus most of those "park" polygons
are lawn you walk around, not across (Koret Plaza is the example that started
this).

This script turns the downloaded tile mosaic (see scripts/fetch_imagery_probe.py
and scripts/tile_slice.py for the metadata format) into a ground-cover raster in
the same local metric frame the routing rasters use:

    0 other/unclassified   1 paved   2 grass   3 tree

Per pixel it looks at colour (excess-green, saturation, brightness) and local
texture. Grass is green and fairly smooth; tree canopy is green but darker and
much more textured; pavement is bright and unsaturated. Deep shadow inside a
lawn is filled in with a morphological close, which is also what makes
tree-shadow holes disappear.

Outputs
  data/imagery-groundcover.png   class raster, 1 byte per pixel (see raster_png)
  data/imagery-groundcover.json  bbox, resolution, thresholds, class areas
  data/_groundcover-review.png   imagery tinted by class (gitignored, for review)

The routing stage (scripts/build_walkable.py) reads the PNG + JSON and removes
vegetated ground from the crossable raster; nothing is decided here.

Usage
  python3 scripts/imagery_groundcover.py data/imagery/campus-grid-z19.json \
      [--zone campus-grid-z19] [--px-m 1.0]
"""
import argparse
import json
import math
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
sys.path.insert(0, HERE)

from raster_png import write_gray_png                       # noqa: E402
from tile_slice import Mosaic                              # noqa: E402
from walkable import to_xy, way_polygon                    # noqa: E402

CLASSES = {0: 'other', 1: 'paved', 2: 'grass', 3: 'tree'}

# Defaults; every one can be overridden from config/overrides.json ->
# walkable.ground_cover.thresholds (the values used are written to the JSON).
DEFAULT_THRESHOLDS = {
    'grass_exg': 0.04,        # (2G - R - B) / (R + G + B): greenness, shadow-safe
    'grass_sat': 0.18,        # HSV saturation 0..1
    'grass_min_val': 18,      # brightness floor; deep shade inside a lawn still counts
    'tree_texture': 26,       # grey-level std over 7x7: canopy is much rougher than mown grass
    'tree_max_val': 120,      # canopy is darker than open lawn
    'paved_max_exg': 0.045,
    'paved_max_sat': 0.30,
    'paved_min_val': 55,
    'closing_m': 3.0,         # fills tree shadows and gaps inside vegetation
    'opening_m': 1.0,         # drops single-pixel speckle
}

# Review tint per class (BGR, since the overlay is written with cv2).
TINT = {0: (70, 70, 70), 1: (200, 200, 200), 2: (40, 170, 60), 3: (30, 70, 20)}


def load_conf():
    with open(os.path.join(ROOT, 'config', 'overrides.json')) as fh:
        return json.load(fh)


def classify(rgb, thr):
    """Colour + texture classifier; returns a class raster (uint8 HxW)."""
    r, g, b = (rgb[:, :, i].astype(np.float32) for i in range(3))
    exg = (2.0 * g - r - b) / (r + g + b + 1e-6)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV).astype(np.float32)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1] / 255.0, hsv[:, :, 2]
    grey = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY).astype(np.float32)
    texture = np.sqrt(np.maximum(cv2.blur(grey * grey, (7, 7)) - cv2.blur(grey, (7, 7)) ** 2, 0))

    grass = (exg > thr['grass_exg']) & (sat > thr['grass_sat']) & (val > thr['grass_min_val'])
    tree = grass & (texture > thr['tree_texture']) & (val < thr['tree_max_val'])
    paved = (~grass) & (exg < thr['paved_max_exg']) & (sat < thr['paved_max_sat']) & (val > thr['paved_min_val'])

    out = np.zeros(rgb.shape[:2], np.uint8)
    out[paved] = 1
    out[grass] = 2
    out[tree] = 3
    return out, {'texture': texture, 'hue': hue}


def clean(classes, px_m, thr):
    """Close shadow gaps inside vegetation, then drop speckle."""
    veg = np.where(classes >= 2, 255, 0).astype(np.uint8)
    k = int(round(thr['closing_m'] / px_m)) * 2 + 1
    veg = cv2.morphologyEx(veg, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    k = max(1, int(round(thr['opening_m'] / px_m)) * 2 + 1)
    veg = cv2.morphologyEx(veg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    tree = (classes == 3) & (veg > 0)
    out = classes.copy()
    out[veg > 0] = 2
    out[tree] = 3
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('metadata', nargs='?', default=os.path.join(DATA, 'imagery', 'campus-grid-z19.json'))
    ap.add_argument('--zone', default=None)
    ap.add_argument('--px-m', type=float, default=1.0, help='raster resolution (metres per pixel)')
    ap.add_argument('--out', default=os.path.join(DATA, 'imagery-groundcover.png'))
    ap.add_argument('--meta-out', default=os.path.join(DATA, 'imagery-groundcover.json'))
    ap.add_argument('--review', default=os.path.join(DATA, '_groundcover-review.png'))
    ap.add_argument('--quiet-review', action='store_true', help='do not write the review PNG')
    args = ap.parse_args()

    conf = load_conf()
    wconf = conf.get('walkable', {})
    gc_conf = wconf.get('ground_cover', {})
    thr = dict(DEFAULT_THRESHOLDS)
    thr.update({k: v for k, v in gc_conf.get('thresholds', {}).items() if not k.startswith('_')})

    params = {'bbox': [31.9022876, 34.7967593, 31.9083710, 34.8068925]}
    params.update({k: v for k, v in wconf.get('params', {}).items() if not k.startswith('_')})
    s, w, n, e = params['bbox']
    px_m = float(args.px_m)

    meta = json.load(open(args.metadata))
    zones = meta['zones'] if isinstance(meta, dict) else meta
    zone = next((z for z in zones if args.zone is None or z['name'] == args.zone), None)
    if zone is None:
        raise SystemExit(f'zone {args.zone!r} not found in {args.metadata}')
    mosaic_path = os.path.join(os.path.dirname(os.path.abspath(args.metadata)), zone['file'])
    mos = Mosaic(zone, mosaic_path)

    # ---- rasterise the mosaic into the routing frame ----------------------
    x0, y0 = to_xy(s, w)
    x1, y1 = to_xy(n, e)
    cols = int(math.ceil((x1 - x0) / px_m)) + 1
    rows = int(math.ceil((y1 - y0) / px_m)) + 1
    xs = x0 + (np.arange(cols) + 0.5) * px_m
    ys = y1 - (np.arange(rows) + 0.5) * px_m
    GX, GY = np.meshgrid(xs, ys)
    lats = GY / 111320.0 + 31.906          # inverse of walkable.to_xy
    lngs = GX / (111320.0 * math.cos(math.radians(31.906))) + 34.806
    pxc, pxr = mos.px(lats, lngs)
    rgb = cv2.remap(np.array(mos.img)[:, :, ::-1], pxc.astype(np.float32), pxr.astype(np.float32),
                    cv2.INTER_AREA)
    print(f'mosaic {zone["name"]}: {rgb.shape[1]}x{rgb.shape[0]} px at {px_m} m/px '
          f'over {n - s:.4f} x {e - w:.4f} deg')

    classes, _extra = classify(rgb, thr)
    classes = clean(classes, px_m, thr)

    # ---- statistics inside the faculty precinct ---------------------------
    campus = np.zeros((rows, cols), np.uint8)
    boundary_conf = wconf.get('campus_boundary', {})
    boundary_polys = []
    if boundary_conf.get('osm_way_ids'):
        core = json.load(open(os.path.join(DATA, 'osm-campus-core.json')))
        for wid in boundary_conf['osm_way_ids']:
            poly = way_polygon(core, wid)
            if poly:
                boundary_polys.append(poly)
    boundary_polys += [p['polygon'] for p in boundary_conf.get('polygons', [])]
    for poly in boundary_polys:
        pts = np.round(np.array([((to_xy(la, lo)[0] - x0) / px_m, (y1 - to_xy(la, lo)[1]) / px_m)
                                 for la, lo in poly], np.float32)).astype(np.int32)
        cv2.fillPoly(campus, [pts], 1)
    inside = campus > 0
    cell_m2 = px_m * px_m
    stats_m2 = {CLASSES[k]: round(float(((classes == k) & inside).sum()) * cell_m2) for k in CLASSES}
    total = sum(stats_m2.values()) or 1
    print('ground cover inside the faculty: '
          + ', '.join(f'{k} {v} m2 ({100.0 * v / total:.0f}%)' for k, v in stats_m2.items()))

    write_gray_png(args.out, classes)
    payload = {
        'source': meta.get('source', 'aerial imagery mosaic'),
        'mosaic': {'file': zone['file'], 'zoom': zone.get('zoom'),
                   'fetched_utc': meta.get('fetched_utc')},
        'bbox': [s, w, n, e],
        'px_per_m': px_m,
        'width': cols,
        'height': rows,
        'classes': CLASSES,
        'thresholds': thr,
        'stats_m2_inside_campus': stats_m2,
        'generated_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'note': ('Derived classification, not imagery: no tile pixels are stored in the repo. '
                 '0=other 1=paved 2=grass 3=tree, one byte per pixel, row-major from the bbox '
                 'north-west corner.'),
    }
    with open(args.meta_out, 'w') as fh:
        json.dump(payload, fh, indent=1)
    print('wrote', args.out, f'({os.path.getsize(args.out) / 1024:.0f} KB) and', args.meta_out)

    # ---- review image: imagery tinted by class ----------------------------
    if args.quiet_review:
        return
    over = np.zeros_like(rgb)
    for k, colour in TINT.items():
        over[classes == k] = colour
    vis = cv2.addWeighted(rgb, 0.45, over, 0.55, 0)
    cv2.imwrite(args.review, vis)
    print('wrote', args.review)


if __name__ == '__main__':
    main()
