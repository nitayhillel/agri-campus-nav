#!/usr/bin/env python3
"""OCR the map region of a poster: text labels (with positions) + colored buildings.

Usage: python3 scripts/ocr_mapregion.py <image_path> <heb|eng> <out_prefix>

Outputs:
  data/<prefix>-maplabels.json       words (psm 11) in original image coords
  data/<prefix>-maplabels-psm12.json words (psm 12)
  data/<prefix>-buildings.json       colored building components (centroid, color)
  data/<prefix>-map-bin.png          binarized map region (inspection)
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import cv2
from PIL import Image
from poster_common import load, colored_mask, solid_components, find_legend_right, tess_words

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')

img_path, lang, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
TESS_LANG = 'heb+eng' if lang == 'heb' else 'eng'

im, arr, W, H = load(img_path)
legend_right = find_legend_right(arr, W, H)
print('image:', img_path, W, 'x', H, 'legend_right:', legend_right)

mx0 = legend_right + 30
my0 = int(H * 0.05)
mx1, my1 = W, int(H * 0.97)
region = arr[my0:my1, mx0:mx1]
g = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)

# labels: adaptive threshold (handles gray buildings + white bg)
binimg = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY, 31, 12)
pil = Image.fromarray(binimg)
scale = 3
big = pil.resize((pil.width * scale, pil.height * scale), Image.LANCZOS)
p = os.path.join(DATA, f'{prefix}-map-bin.png')
big.save(p)
for psm in (11, 12):
    words = tess_words(binimg, mx0, my0, psm=psm, scale=scale, lang=TESS_LANG,
                       tag=f'_{prefix}m{psm}')
    # tess_words works on the binarized region array directly
    out = os.path.join(DATA, f'{prefix}-maplabels{"" if psm == 11 else "-psm12"}.json')
    json.dump(words, open(out, 'w'), ensure_ascii=False)
    print(f'psm {psm}: {len(words)} words -> {out}')

# colored buildings
comps = solid_components(colored_mask(region), min_area=300, min_w=12, min_h=12)
blds = []
for c in comps:
    if c['x'] + mx0 < legend_right + 30:
        continue
    ys, xs = np.where(colored_mask(region) > 0)
    blds.append(c)
# median color per component
mask = colored_mask(region)
solid = np.zeros_like(mask)
cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
cv2.drawContours(solid, cnts, -1, 1, -1)
n, lab, stats, cent = cv2.connectedComponentsWithStats(solid, 8)
out_b = []
for i in range(1, n):
    x, y, w, h, area = stats[i]
    if area < 300 or w < 12 or h < 12:
        continue
    if x + mx0 < legend_right + 30:
        continue
    ys, xs = np.where(lab == i)
    color = [int(v) for v in np.median(region[ys, xs], axis=0)]
    out_b.append({'x': int(x) + mx0, 'y': int(y) + my0, 'w': int(w), 'h': int(h),
                  'area': int(area), 'cx': float(cent[i][0]) + mx0,
                  'cy': float(cent[i][1]) + my0, 'color': color})
out_b.sort(key=lambda b: -b['area'])
json.dump(out_b, open(os.path.join(DATA, f'{prefix}-buildings.json'), 'w'), indent=1)
print('colored map components:', len(out_b))
print('done')
