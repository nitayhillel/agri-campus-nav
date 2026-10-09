#!/usr/bin/env python3
"""Generate PWA icons (plain green tile with a white route mark)."""
import os
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'public', 'icons')
os.makedirs(OUT, exist_ok=True)
for size in (192, 512):
    im = Image.new('RGB', (size, size), (47, 107, 58))
    d = ImageDraw.Draw(im)
    s = size / 512
    d.line([(150*s, 360*s), (250*s, 250*s), (300*s, 300*s), (370*s, 150*s)], fill=(255, 255, 255), width=int(40*s))
    d.ellipse([(120*s, 330*s), (180*s, 390*s)], fill=(26, 115, 232))
    d.ellipse([(340*s, 120*s), (400*s, 180*s)], fill=(255, 255, 255))
    im.save(os.path.join(OUT, f'icon-{size}.png'))
print('icons written')
