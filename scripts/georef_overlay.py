#!/usr/bin/env python3
"""Draw OSM campus building outlines (red) onto the English-aligned poster using
the current georeference (data/georef.json). Visual QA only."""
import os, json, math
import numpy as np
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')
g = json.load(open(os.path.join(DATA, 'georef.json')))
M = np.array(g['affine_px_to_lnglat'])
# invert px->lnglat to lnglat->px
A = M[:, :2]; t = M[:, 2]
Ainv = np.linalg.inv(A)
def ll_to_px(lng, lat):
    return Ainv @ (np.array([lng, lat]) - t)
core = json.load(open(os.path.join(DATA, 'osm-campus-core.json')))
img = Image.open(os.path.join(DATA, 'map-eng-2015-aligned.png')).convert('RGB')
d = ImageDraw.Draw(img)
BBOX = (31.8990, 34.7980, 31.9140, 34.8150)
n = 0
for e in core['elements']:
    if e['type'] != 'way' or not e.get('tags', {}).get('building') or not e.get('geometry'):
        continue
    pts = [ll_to_px(p['lon'], p['lat']) for p in e['geometry']]
    if not all(BBOX[0] <= p['lat'] <= BBOX[2] and BBOX[1] <= p['lon'] <= BBOX[3] for p in e['geometry']):
        continue
    d.line([tuple(p) for p in pts] + [tuple(pts[0])], fill=(255, 0, 0), width=2)
    n += 1
img.save(os.path.join(DATA, 'georef-overlay.png'))
print('drew', n, 'buildings -> data/georef-overlay.png')
