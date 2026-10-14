#!/usr/bin/env python3
"""Trace walkable open ground from the 2015 faculty poster.

The poster is a real map: buildings are filled grey (legend: "Buildings"), lawns
green, building of academic units yellow, and open paved ground is left white.
OSM maps the plazas only in patches, so the poster is the better source for them
(Koret Plaza in particular). This script:

  1. takes a seed point that you know is walkable (e.g. inside Koret Plaza),
  2. flood-fills the poster's open (white) region containing it, clipped to the
     campus boundary polygon,
  3. subtracts the poster's grey building shapes inside that region,
  4. simplifies both to polygons and writes data/poster-areas.json, ready to
     paste into config/overrides.json (walkable.include_areas / extra_obstacles).

Nothing is applied automatically: review the polygons on /walkability first.

Usage:
  python3 scripts/poster_walkable.py --name "Koret Plaza" --seed 31.90545,34.80315
  python3 scripts/poster_walkable.py --name "X" --seed LAT,LNG --poster data/map-eng-2015-aligned.png \
      --max-area-m2 40000 --out data/poster-areas.json
"""
import argparse
import json
import math
import os
import sys

import numpy as np
import cv2
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
DATA = os.path.join(ROOT, 'data')
sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--name', required=True)
    ap.add_argument('--seed', required=True, help='lat,lng of a point on the open ground')
    ap.add_argument('--poster', default=os.path.join(DATA, 'map-eng-2015-aligned.png'),
                    help='poster in pixel space of data/georef.json')
    ap.add_argument('--out', default=os.path.join(DATA, 'poster-areas.json'))
    ap.add_argument('--max-area-m2', type=float, default=25000.0,
                    help='abort if the traced region is bigger than this (usually a leak)')
    ap.add_argument('--white', type=int, default=235, help='white threshold (0-255)')
    ap.add_argument('--simplify-px', type=float, default=1.6)
    ap.add_argument('--min-width-m', type=float, default=6.0,
                    help='drop corridors narrower than this (open poster ground leaks between '
                         'buildings through driveways; a plaza is much wider)')
    ap.add_argument('--kind', default='paved-area')
    ap.add_argument('--limit', default=None,
                    help='south,west,north,east box the traced region must stay inside '
                         '(open ground usually leaks between buildings, so name the block)')
    ap.add_argument('--auto-limit-m', type=float, default=None,
                    help='instead of --limit, keep only open ground within this distance of the seed')
    args = ap.parse_args()

    geo = json.load(open(os.path.join(DATA, 'georef.json')))
    M = np.array(geo['affine_px_to_lnglat'])          # [[lng],[lat]] x [x,y,1]
    A = M[:, :2]
    Ainv = np.linalg.inv(A)
    T = M[:, 2]

    def to_px(lat, lng):
        v = Ainv @ np.array([lng - T[0], lat - T[1]])
        return float(v[0]), float(v[1])

    def to_ll(x, y):
        v = M @ np.array([x, y, 1.0])
        return float(v[1]), float(v[0])

    m_per_px = geo.get('scale_m_per_px', 0.40993056375194054)
    im = np.array(Image.open(args.poster).convert('RGB')).astype(int)
    H, W = im.shape[:2]
    mn = im.min(axis=2)
    white = (mn > args.white).astype(np.uint8)

    # campus boundary from OSM (same way the walkable pipeline uses)
    conf = json.load(open(os.path.join(ROOT, 'config', 'overrides.json')))
    wconf = conf.get('walkable', {})
    core = json.load(open(os.path.join(DATA, 'osm-campus-core.json')))
    from walkable import way_polygon
    boundary = None
    for wid in wconf.get('campus_boundary', {}).get('osm_way_ids', []):
        ring = way_polygon(core, wid)
        if ring:
            pts = np.round(np.array([to_px(la, lo) for la, lo in ring], np.float32)).astype(np.int32)
            m = np.zeros_like(white)
            cv2.fillPoly(m, [pts], 1)
            boundary = m if boundary is None else np.maximum(boundary, m)
    if boundary is not None:
        white = white * boundary

    slat, slng = (float(v) for v in args.seed.split(','))
    sx, sy = to_px(slat, slng)
    sx, sy = int(round(sx)), int(round(sy))
    print(f'seed pixel ({sx},{sy}) white={white[sy, sx]}')
    if white[sy, sx] == 0:
        raise SystemExit('seed is not on open (white) ground — pick another point')

    # Keep the region near the seed: the poster's white ground is continuous through
    # the gaps between buildings, so a plain flood fill leaks into the whole campus.
    keep = np.ones_like(white)
    if args.limit:
        s_, w_, n_, e_ = (float(v) for v in args.limit.split(','))
        (px0, py0) = to_px(n_, w_)     # top-left in pixels
        (px1, py1) = to_px(s_, e_)
        x0, x1 = sorted((int(px0), int(px1)))
        y0, y1 = sorted((int(py0), int(py1)))
        keep = np.zeros_like(white)
        keep[max(0, y0):y1, max(0, x0):x1] = 1
    elif args.auto_limit_m:
        yy, xx = np.mgrid[0:H, 0:W]
        keep = ((xx - sx) ** 2 + (yy - sy) ** 2) <= (args.auto_limit_m / m_per_px) ** 2

    # flood fill the open region containing the seed
    ff = (white * keep).copy()
    mask = np.zeros((H + 2, W + 2), np.uint8)
    cv2.floodFill(ff, mask, (sx, sy), 2, loDiff=0, upDiff=0,
                  flags=8 | cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    region = (mask[1:-1, 1:-1] == 255).astype(np.uint8) | ((ff == 2).astype(np.uint8))
    region = cv2.morphologyEx(region * 255, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    # Keep only ground that is wide open: opening with a disc of min_width/2 throws
    # away thin corridors (driveways between buildings) while a plaza survives.
    if args.min_width_m > 0:
        r = max(1, int(round(args.min_width_m / 2.0 / m_per_px)))
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        opened = cv2.morphologyEx(region, cv2.MORPH_OPEN, k)
        ncc, lab2 = cv2.connectedComponents(opened, 8)
        seed_label = lab2[sy, sx]
        if seed_label == 0:
            print('warning: the seed sits in a corridor narrower than --min-width-m; '
                  'keeping the un-opened region')
        else:
            region = ((lab2 == seed_label).astype(np.uint8) * 255)
            # grow back to the original outline (but not into the corridors)
            region = cv2.dilate(region, k) & (cv2.morphologyEx(region, cv2.MORPH_CLOSE, k) | region)
            region = (region & ((mask[1:-1, 1:-1] == 255) | (ff == 2)).astype(np.uint8) * 255)

    # area in m2: 1 poster px = geo scale 0.41 m
    area_m2 = float((region > 0).sum()) * m_per_px * m_per_px
    print(f'traced region: {int((region>0).sum())} px = {area_m2:.0f} m2')
    if area_m2 > args.max_area_m2:
        raise SystemExit(f'region is {area_m2:.0f} m2 > --max-area-m2 {args.max_area_m2:.0f}; '
                         'it probably leaked — pick a seed better inside, or raise the limit')

    # grey poster buildings inside the region become obstacles
    R, G, B = im[:, :, 0], im[:, :, 1], im[:, :, 2]
    mx = np.maximum(np.maximum(R, G), B)
    mnc = np.minimum(np.minimum(R, G), B)
    grey = ((mx - mnc) < 14) & (mx > 150) & (mx < 225)
    grey = (grey & (region > 0)).astype(np.uint8) * 255
    grey = cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    def ring_of(contour):
        ap = cv2.approxPolyDP(contour, args.simplify_px, True)
        ring = []
        for p in ap[:, 0, :]:
            lat, lng = to_ll(float(p[0]), float(p[1]))
            ring.append([round(lat, 7), round(lng, 7)])
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return ring

    cs, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cs = [c for c in cs if cv2.contourArea(c) * m_per_px ** 2 > 30]
    area_ring = None
    if cs:
        big = max(cs, key=cv2.contourArea)
        area_ring = ring_of(big)
    if area_ring is None:
        raise SystemExit('empty region')

    # Structures *inside* the region: a contour trace only follows the outside, so
    # anything the poster draws inside the open ground (a colonnade, steps, a kiosk)
    # would be swallowed by the filled polygon. Anything grey that sits in a hole of
    # the region becomes an obstacle.
    holes = np.zeros_like(region)
    for c in cs:
        cv2.drawContours(holes, [c], -1, 255, -1)
    holes = ((holes > 0) & (region == 0)).astype(np.uint8) * 255
    interior = cv2.bitwise_and(grey, holes)
    interior = cv2.morphologyEx(interior, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    n, lab, stats, _ = cv2.connectedComponentsWithStats(
        cv2.bitwise_or(interior, np.zeros_like(interior)), 8)
    obstacles = []
    for i in range(1, n):
        if stats[i, 4] * m_per_px ** 2 < 12:      # ignore specks/hatching
            continue
        cs2, _ = cv2.findContours((lab == i).astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        ring = ring_of(max(cs2, key=cv2.contourArea))
        if len(ring) < 4:
            continue
        xs = [p[1] for p in ring]
        ys = [p[0] for p in ring]
        wm = (max(xs) - min(xs)) * 111320 * math.cos(math.radians(sum(ys) / len(ys)))
        hm = (max(ys) - min(ys)) * 111320
        obstacles.append({'name': f'{args.name} structure {len(obstacles) + 1}', 'kind': 'building',
                          'source': 'poster-2015', 'polygon': ring,
                          'area_m2': round(stats[i, 4] * m_per_px ** 2), 'bbox_m': [round(wm), round(hm)]})
    obstacles.sort(key=lambda o: -o['area_m2'])

    out = {
        'generated_from': os.path.basename(args.poster),
        'm_per_px': m_per_px,
        'seed': [slat, slng],
        'include_areas': [{'name': args.name, 'kind': args.kind, 'source': 'poster-2015',
                           'polygon': area_ring, 'area_m2': round(area_m2),
                           'note': f'traced from the 2015 poster (seed {slat},{slng})'}],
        'extra_obstacles': obstacles,
    }
    json.dump(out, open(args.out, 'w'), ensure_ascii=False, indent=1)
    print(f'wrote {args.out}: 1 area ({round(area_m2)} m2, {len(area_ring)} pts), '
          f'{len(obstacles)} structures inside')
    for o in obstacles[:10]:
        print(f"    structure {o['area_m2']:>5} m2  bbox {o['bbox_m']} m")

    # review overlay
    vis = np.array(Image.open(args.poster).convert('RGB'))
    vis[region > 0] = (0.5 * vis[region > 0] + 0.5 * np.array([80, 200, 80])).astype(np.uint8)
    vis[grey > 0] = (0.45 * vis[grey > 0] + 0.55 * np.array([220, 60, 60])).astype(np.uint8)
    vis[interior > 0] = np.array([255, 0, 255], np.uint8)
    x0, y0 = to_px(*[c for c in np.array(area_ring).mean(0)])
    pad = 350
    x0, y0 = int(x0), int(y0)
    crop = vis[max(0, y0 - pad):y0 + pad, max(0, x0 - pad):x0 + pad]
    png = os.path.join(DATA, f'_{args.name.replace(" ", "-").lower()}-trace.png')
    Image.fromarray(crop).save(png)
    print('review crop', png)


if __name__ == '__main__':
    main()
