#!/usr/bin/env python3
"""Slice an Esri World Imagery tile mosaic into readable, georeferenced crops.

The offline data pipeline has no route to Esri, so imagery arrives as a
downloaded tile mosaic plus a metadata JSON. This script turns that into PNG
slices named by their centre coordinates (readable by eye / by the agent) and
prints where known landmarks fall, so the georeference can be sanity-checked
before anything is derived from the pixels.

Metadata JSON expected (the format used by the fetch job):

  {"zones": [{"name": "...", "file": "campus-grid-z19.jpg", "zoom": 19,
              "tiles": {"x0": 312821, "x1": 312849, "y0": 213054, "y1": 213085},
              "size_px": [7424, 8192],
              "bbox_lat_lng": {"north": ..., "west": ..., "south": ..., "east": ...}}]}

Watermark convention (Web Mercator, XYZ):
  x = floor((lng + 180) / 360 * 2**z)
  y = floor((1 - asinh(tan(lat)) / pi) / 2 * 2**z)

Usage:
  python3 scripts/tile_slice.py data/imagery/campus-grid-z19.json \
      --box 31.9050,34.8050,31.9072,34.8056 --out data/_imagery \
      [--scale 2] [--print-point 31.9066,34.8045,"Koret Plaza"]
"""
import argparse
import json
import math
import os

import numpy as np
from PIL import Image


def tile_xy(lat, lng, z):
    """Web Mercator tile coordinate (float). Works for scalars and arrays."""
    n = 2 ** z
    lat = np.asarray(lat, dtype=np.float64)
    lng = np.asarray(lng, dtype=np.float64)
    x = (lng + 180.0) / 360.0 * n
    y = (1.0 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2.0 * n
    if x.ndim == 0:
        return float(x), float(y)
    return x, y


def xy_lat_lng(x, y, z):
    n = 2 ** z
    lng = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    return lat, lng


class Mosaic:
    """A tile mosaic with a pixel -> lat/lng mapping."""

    def __init__(self, zone, path):
        self.zone = zone
        self.z = int(zone['zoom'])
        t = zone['tiles']
        self.x0, self.x1 = int(t['x0']), int(t['x1'])
        self.y0, self.y1 = int(t['y0']), int(t['y1'])
        self.img = Image.open(path).convert('RGB')
        self.w, self.h = self.img.size
        exp_w = (self.x1 - self.x0 + 1) * 256
        exp_h = (self.y1 - self.y0 + 1) * 256
        if (self.w, self.h) != (exp_w, exp_h):
            raise SystemExit(f'{path}: {self.w}x{self.h} does not match the tile range '
                             f'({self.x1 - self.x0 + 1}x{self.y1 - self.y0 + 1} tiles = {exp_w}x{exp_h})')
        # mosaic pixel -> absolute tile coordinate
        self.px_per_tile_x = self.w / (self.x1 - self.x0 + 1)
        self.px_per_tile_y = self.h / (self.y1 - self.y0 + 1)

    def px(self, lat, lng):
        tx, ty = tile_xy(lat, lng, self.z)
        return ((tx - self.x0) * self.px_per_tile_x, (ty - self.y0) * self.px_per_tile_y)

    def ll(self, px, py):
        tx = self.x0 + px / self.px_per_tile_x
        ty = self.y0 + py / self.px_per_tile_y
        return xy_lat_lng(tx, ty, self.z)

    def crop_box(self, south, west, north, east, scale=1.0, pad_m=0.0):
        """Crop a lat/lng box (deg>0 padded by pad_m metres) and scale it."""
        dlat = pad_m / 111320.0
        dlon = pad_m / (111320.0 * math.cos(math.radians((south + north) / 2)))
        x0, y0 = self.px(north + dlat, west - dlon)   # top-left
        x1, y1 = self.px(south - dlat, east + dlon)   # bottom-right
        x0, x1 = sorted((max(0, int(math.floor(x0))), min(self.w, int(math.ceil(x1)))))
        y0, y1 = sorted((max(0, int(math.floor(y0))), min(self.h, int(math.ceil(y1)))))
        crop = self.img.crop((x0, y0, x1, y1))
        if scale != 1.0:
            crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
        lat_top, lng_left = self.ll(x0, y0)
        lat_bot, lng_right = self.ll(x1, y1)
        return crop, (lat_top, lng_left, lat_bot, lng_right)   # n, w, s, e


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('metadata', help='tile metadata JSON')
    ap.add_argument('--zone', default=None, help='zone name (default: first zone)')
    ap.add_argument('--box', default=None, help='south,west,north,east to crop')
    ap.add_argument('--out', default=None, help='output directory for slices')
    ap.add_argument('--name', default='crop', help='slice name prefix')
    ap.add_argument('--scale', type=float, default=1.0)
    ap.add_argument('--grid', type=int, default=0, help='split the box into an NxN grid of slices')
    ap.add_argument('--print-point', action='append', default=[],
                    help='lat,lng[,label] whose mosaic pixel is printed')
    args = ap.parse_args()

    meta = json.load(open(args.metadata))
    zones = meta['zones'] if isinstance(meta, dict) else meta
    zone = next((z for z in zones if args.zone is None or z['name'] == args.zone), None)
    if zone is None:
        raise SystemExit(f'zone {args.zone!r} not found in {args.metadata}')
    base = os.path.dirname(os.path.abspath(args.metadata))
    m = Mosaic(zone, os.path.join(base, zone['file']))
    bb = zone['bbox_lat_lng']
    n_formula = 156543.03392 * math.cos(math.radians((bb['north'] + bb['south']) / 2)) / (2 ** m.z)
    print(f"zone {zone['name']}: z{m.z} tiles x {m.x0}..{m.x1} y {m.y0}..{m.y1}, image {m.w}x{m.h}")
    print(f"  bbox n {bb['north']:.6f} w {bb['west']:.6f} s {bb['south']:.6f} e {bb['east']:.6f}")
    print(f"  metres/px: from tile maths {n_formula:.4f}, tile-size implied "
          f"{(bb['north'] - bb['south']) * 111320 / m.h:.4f}")
    # corners round-trip: mosaic (0,0) and (w,h) must reproduce the bbox
    for label, (px, py) in (('top-left', (0, 0)), ('bottom-right', (m.w, m.h))):
        lat, lng = m.ll(px, py)
        print(f'  {label} pixel -> {lat:.6f},{lng:.6f}')

    for spec in args.print_point:
        parts = spec.split(',')
        lat, lng = float(parts[0]), float(parts[1])
        label = parts[2] if len(parts) > 2 else ''
        px, py = m.px(lat, lng)
        back = m.ll(px, py)
        print(f'  {label or "point"} {lat},{lng} -> pixel ({px:.1f},{py:.1f}) -> {back[0]:.6f},{back[1]:.6f}')

    if not args.box or not args.out:
        return
    s, w, n, e = (float(v) for v in args.box.split(','))
    os.makedirs(args.out, exist_ok=True)
    if args.grid > 1:
        k = args.grid
        for i in range(k):
            for j in range(k):
                ss = s + (n - s) * i / k
                nn = s + (n - s) * (i + 1) / k
                ww = w + (e - w) * j / k
                ee = w + (e - w) * (j + 1) / k
                crop, bounds = m.crop_box(ss, ww, nn, ee, scale=args.scale)
                path = os.path.join(args.out, f'{args.name}-r{i}c{j}.png')
                crop.save(path)
                print(f'  {path} {crop.size} n{bounds[0]:.5f} w{bounds[1]:.5f} '
                      f's{bounds[2]:.5f} e{bounds[3]:.5f}')
    else:
        crop, bounds = m.crop_box(s, w, n, e, scale=args.scale)
        path = os.path.join(args.out, f'{args.name}.png')
        crop.save(path)
        print(f'  {path} {crop.size} n{bounds[0]:.5f} w{bounds[1]:.5f} '
              f's{bounds[2]:.5f} e{bounds[3]:.5f}')


if __name__ == '__main__':
    main()
