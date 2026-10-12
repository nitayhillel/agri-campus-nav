#!/usr/bin/env python3
"""TEMPORARY probe helper (not part of the app pipeline).

Downloads Esri "World Imagery" satellite/aerial tiles so the walkability
question (paved vs. grass/planted) can be reviewed against real imagery.
Run by .github/workflows/imagery-probe.yml; output is pushed to the throw-away
`imagery-probe` branch.

Usage:
  python scripts/fetch_imagery_probe.py grid19        # whole campus at 0.25 m/px
  python scripts/fetch_imagery_probe.py zones         # a few overview/zoom windows
"""
import io
import json
import math
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'imagery-probe')
TILE = ('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery'
        '/MapServer/tile/{z}/{y}/{x}')
UA = 'agri-campus-nav-imagery-probe/1.0 (one-off walkability review; contact: repo owner)'

# campus walkway-graph extent, plus margin
CAMPUS = (31.8975, 34.7975, 31.9155, 34.8165)  # south, west, north, east

ZONES = [
    ('overview-z17', 31.90600, 34.80550, 2200, 17),
    ('campus-z18', 31.90550, 34.80500, 1200, 18),
    ('nw-administration-z19', 31.90630, 34.80330, 450, 19),
    ('ne-brody-volcani-z19', 31.90630, 34.80650, 450, 19),
    ('sw-koret-plaza-z19', 31.90410, 34.80330, 450, 19),
    ('se-vet-dorms-z19', 31.90410, 34.80650, 450, 19),
    ('south-academon-z19', 31.90260, 34.80520, 450, 19),
    ('west-greenhouses-z19', 31.90400, 34.80160, 450, 19),
]


def deg2num(lat, lng, z):
    n = 2.0 ** z
    x = (lng + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def num2deg(x, y, z):
    n = 2.0 ** z
    return (math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n)))), x / n * 360.0 - 180.0)


def fetch_tile(z, x, y, tries=4):
    url = TILE.format(z=z, y=y, x=x)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=45) as r:
                data = r.read()
            if len(data) > 500:
                return Image.open(io.BytesIO(data)).convert('RGB')
            last = f'short response {len(data)}B'
        except Exception as e:  # noqa: BLE001
            last = repr(e)
        time.sleep(1.0 * (i + 1))
    print(f'  !! tile z{z}/{y}/{x} failed: {last}', file=sys.stderr)
    return None


def tile_range(lat_s, lng_w, lat_n, lng_e, z):
    x0f, y0f = deg2num(lat_n, lng_w, z)
    x1f, y1f = deg2num(lat_s, lng_e, z)
    return int(math.floor(x0f)), int(math.floor(y0f)), int(math.floor(x1f)), int(math.floor(y1f))


def build_grid(z, lat_s, lng_w, lat_n, lng_e, name, stride=6, quality=72):
    x0, y0, x1, y1 = tile_range(lat_s, lng_w, lat_n, lng_e, z)
    w, h = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
    print(f'{name}: z{z} x {x0}..{x1} y {y0}..{y1} -> {w}x{h}px, {(x1 - x0 + 1) * (y1 - y0 + 1)} tiles')
    mosaic = Image.new('RGB', (w, h), (24, 24, 24))
    todo = [(tx, ty) for ty in range(y0, y1 + 1) for tx in range(x0, x1 + 1)]
    missing = 0
    done = 0
    with ThreadPoolExecutor(max_workers=stride) as ex:
        for (tx, ty), im in zip(todo, ex.map(lambda t: fetch_tile(z, t[0], t[1]), todo)):
            done += 1
            if im is None:
                missing += 1
            else:
                mosaic.paste(im, ((tx - x0) * 256, (ty - y0) * 256))
            if done % 100 == 0:
                print(f'   {done}/{len(todo)} tiles, {missing} missing')
    path = os.path.join(OUT_DIR, f'{name}.jpg')
    mosaic.save(path, quality=quality, optimize=True)
    nw_lat, nw_lng = num2deg(x0, y0, z)
    se_lat, se_lng = num2deg(x1 + 1, y1 + 1, z)
    print(f'  saved {path} ({os.path.getsize(path) / 1e6:.2f} MB), missing {missing}')
    return {
        'name': name, 'file': f'{name}.jpg', 'zoom': z,
        'tiles': {'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1},
        'size_px': [w, h],
        'metres_per_px_at_centre': round(156543.03392 * math.cos(math.radians((lat_s + lat_n) / 2)) / (2 ** z), 4),
        'bbox_lat_lng': {'north': nw_lat, 'west': nw_lng, 'south': se_lat, 'east': se_lng},
        'missing_tiles': missing,
    }


def build_zone(name, lat, lng, window_m, z, quality=75):
    half = window_m / 2.0
    dlat = half / 111320.0
    dlng = half / (111320.0 * math.cos(math.radians(lat)))
    return build_grid(z, lat - dlat, lng - dlng, lat + dlat, lng + dlng, name, quality=quality)


def load_manifest():
    p = os.path.join(OUT_DIR, 'manifest.json')
    if os.path.exists(p):
        return json.load(open(p))
    return {'source': 'Esri World Imagery tile service (Vantor/Vivid Advanced)', 'zones': []}


def save_manifest(m):
    m['fetched_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    with open(os.path.join(OUT_DIR, 'manifest.json'), 'w') as f:
        json.dump(m, f, indent=1)


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else 'zones'
    os.makedirs(OUT_DIR, exist_ok=True)
    m = load_manifest()
    have = {z['name'] for z in m['zones']}
    if what == 'grid19':
        zones = [build_grid(19, *CAMPUS, name='campus-grid-z19')]
    elif what == 'grid20':
        # extra-detail windows, centred on the areas the first pass flagged
        windows = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else []
        zones = [build_grid(20, lat - 0.00135, lng - 0.0016, lat + 0.00135, lng + 0.0016,
                            name=f'detail-z20-{n}', stride=4, quality=80)
                 for n, lat, lng in windows]
    else:
        zones = [build_zone(*z) for z in ZONES]
    m['zones'] = [z for z in m['zones'] if z['name'] not in {zz['name'] for zz in zones}] + zones
    save_manifest(m)
    print('manifest written:', [z['name'] for z in zones])


if __name__ == '__main__':
    main()
