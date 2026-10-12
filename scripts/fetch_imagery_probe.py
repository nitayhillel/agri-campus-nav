#!/usr/bin/env python3
"""TEMPORARY probe helper (not part of the app pipeline).

Downloads Esri "World Imagery" satellite/aerial tiles for the Rehovot campus area
so the walkability (grass vs. paved) question can be reviewed against imagery.

Run by .github/workflows/imagery-probe.yml; the resulting JPEGs are pushed to the
throw-away `imagery-probe` branch and are NOT meant to be merged into main.

Tile scheme: XYZ / Web Mercator, 256 px tiles.
  https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}
"""
import io
import json
import math
import os
import sys
import time
import urllib.request

from PIL import Image

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'imagery-probe')
TILE = ('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery'
        '/MapServer/tile/{z}/{y}/{x}')
UA = 'agri-campus-nav-imagery-probe/1.0 (one-off walkability review; contact: repo owner)'

# (name, centre lat, centre lng, window in metres, zoom)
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
    lat_r = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n
    return x, y


def num2deg(x, y, z):
    n = 2.0 ** z
    lng = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lng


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
        time.sleep(1.5 * (i + 1))
    print(f'  !! tile z{z}/{y}/{x} failed: {last}', file=sys.stderr)
    return None


def build_zone(name, lat, lng, window_m, z, quality=78):
    metres_per_px = 156543.03392 * math.cos(math.radians(lat)) / (2 ** z)
    half = window_m / 2.0
    x0f, y0f = deg2num(lat + half / 111320.0, lng - half / (111320.0 * math.cos(math.radians(lat))), z)
    x1f, y1f = deg2num(lat - half / 111320.0, lng + half / (111320.0 * math.cos(math.radians(lat))), z)
    x0, x1 = int(math.floor(x0f)), int(math.floor(x1f))
    y0, y1 = int(math.floor(y0f)), int(math.floor(y1f))
    w, h = (x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256
    print(f'{name}: z{z} tiles x {x0}..{x1} y {y0}..{y1} -> {w}x{h}px @ {metres_per_px:.3f} m/px')
    mosaic = Image.new('RGB', (w, h), (32, 32, 32))
    missing = 0
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            im = fetch_tile(z, tx, ty)
            if im is None:
                missing += 1
                continue
            mosaic.paste(im, ((tx - x0) * 256, (ty - y0) * 256))
    path = os.path.join(OUT_DIR, f'{name}.jpg')
    mosaic.save(path, quality=quality, optimize=True)
    nw_lat, nw_lng = num2deg(x0, y0, z)
    se_lat, se_lng = num2deg(x1 + 1, y1 + 1, z)
    print(f'  saved {path} ({os.path.getsize(path) / 1e6:.2f} MB), missing tiles: {missing}')
    return {
        'name': name,
        'file': f'{name}.jpg',
        'zoom': z,
        'tiles': {'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1},
        'size_px': [w, h],
        'metres_per_px_at_centre': round(metres_per_px, 4),
        'bbox_lat_lng': {'north': nw_lat, 'west': nw_lng, 'south': se_lat, 'east': se_lng},
        'missing_tiles': missing,
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    manifest = []
    for name, lat, lng, window, z in ZONES:
        manifest.append(build_zone(name, lat, lng, window, z))
    with open(os.path.join(OUT_DIR, 'manifest.json'), 'w') as f:
        json.dump({'source': 'Esri World Imagery tile service (Vantor/Vivid Advanced)',
                   'fetched_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                   'zones': manifest}, f, indent=1)
    print('manifest written')


if __name__ == '__main__':
    main()
