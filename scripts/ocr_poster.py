#!/usr/bin/env python3
"""Generalized poster legend parser.

Usage: python3 scripts/ocr_poster.py <image_path> <heb|eng> <out_prefix>

Pipeline: find legend extent -> binarize (fixed text threshold) -> text lines
from row profile -> row cells (line x colored component) -> per-row OCR with
number/name split at the largest internal gap -> per-table number-column
detection -> tables (x-overlap + y-contiguity) -> titles/headers -> category
classification -> name voting per color group.

Outputs: data/<prefix>-tables.json, data/<prefix>-meta.json, data/<prefix>-rows-vis.png
"""
import os, sys, json, re
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import cv2
from PIL import Image, ImageDraw
from poster_common import (load, colored_mask, solid_components, find_legend_right,
                           otsu, profile_lines, tess_words, HB, TEXT_THR)

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')

img_path, lang, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
TESS_LANG = 'heb+eng' if lang == 'heb' else 'eng'

im, arr, W, H = load(img_path)
print('image:', img_path, W, 'x', H, 'lang:', lang)

legend_right = find_legend_right(arr, W, H)
print('legend_right =', legend_right)

LY0 = int(H * 0.06)
lx0, ly0, lx1, ly1 = 0, LY0, legend_right + 3, H
panel = arr[ly0:ly1, lx0:lx1]
g = cv2.cvtColor(panel, cv2.COLOR_RGB2GRAY)
PH, PW = g.shape
dark = (g < TEXT_THR).astype(np.uint8)

comps = solid_components(colored_mask(panel), min_area=500, min_w=60, min_h=20)
print('legend colored components:', len(comps))

lines = profile_lines(dark)
print('text lines:', len(lines))

line_comps = []
for li, L in enumerate(lines):
    for c in comps:
        ov = min(L['y1'], c['y1']) - max(L['y0'], c['y'])
        if ov > 0.4 * (L['y1'] - L['y0']):
            line_comps.append((li, c))
print('line-component overlaps:', len(line_comps))

comp_lines = {}
for li, c in line_comps:
    comp_lines.setdefault(c['id'], []).append(li)
for cid in comp_lines:
    comp_lines[cid] = sorted(set(comp_lines[cid]))


def row_bounds(cid, li):
    lis = comp_lines[cid]
    ys = [(lines[i]['y0'] + lines[i]['y1']) / 2 for i in lis]
    yc = (lines[li]['y0'] + lines[li]['y1']) / 2
    pos = lis.index(li)
    med_h = float(np.median(np.diff(ys))) if len(ys) > 1 else 26.0
    y0 = (ys[pos - 1] + yc) / 2 if pos > 0 else yc - med_h / 2
    y1 = (yc + ys[pos + 1]) / 2 if pos < len(ys) - 1 else yc + med_h / 2
    return y0, y1


NUM_RE = re.compile(r'^[0-9OoIl|]{1,4}[A-Za-z]?$')


def norm_num(s):
    s = s.replace('O', '0').replace('o', '0').replace('I', '1').replace('l', '1').replace('|', '1')
    if len(s) > 1 and s[-1].isalpha():
        return s[:-1] + s[-1].upper()
    return s


def split_at_largest_gap(binfull):
    colhas = (binfull < 128).any(axis=0)
    N = len(colhas)
    lo, hi = int(N * 0.15), int(N * 0.85)
    best_gap, best_x = 0, None
    x = lo
    while x < hi:
        if not colhas[x]:
            x0 = x
            while x < hi and not colhas[x]:
                x += 1
            if x - x0 > best_gap:
                best_gap, best_x = x - x0, x0
        else:
            x += 1
    if best_x is None or best_gap < 25:
        return None
    return best_x, best_x + best_gap


rows = []
vis = Image.fromarray(panel.copy())
vdraw = ImageDraw.Draw(vis)
palette = [(230, 57, 70), (69, 123, 157), (46, 139, 87), (255, 159, 28),
           (111, 66, 193), (0, 180, 216), (214, 69, 165), (140, 86, 75)]
for ri, (li, c) in enumerate(line_comps):
    ry0, ry1 = row_bounds(c['id'], li)
    X0 = max(0, c['x'] - 2)
    X1 = min(PW, c['x1'] + 2)
    Y0 = int(max(0, ry0))
    Y1 = int(min(PH, ry1))
    crop_g = g[Y0:Y1, X0:X1]
    crop_rgb = panel[Y0:Y1, X0:X1]
    ty0 = max(0, int(lines[li]['y0'] + 3) - Y0)
    ty1 = min(crop_g.shape[0], int(lines[li]['y1'] - 3) - Y0)
    band_g = crop_g[ty0:ty1]
    band_rgb = crop_rgb[ty0:ty1]
    sel = band_g >= TEXT_THR
    color = [int(v) for v in np.median(band_rgb[sel], axis=0)] if sel.sum() > 10 else None
    t_cell = otsu(crop_g) if crop_g.size else 128
    bg_level = float(np.median(band_g[sel])) if sel.sum() > 10 else 200.0
    thr_cell = min(max(t_cell, 80), bg_level - 25)
    binfull = np.where(crop_g < thr_cell, 0, 255).astype(np.uint8)
    gap = split_at_largest_gap(binfull)
    if gap:
        gs, ge = gap
        parts = [(binfull[:, :gs], lx0 + X0), (binfull[:, ge:], lx0 + X0 + ge)]
    else:
        parts = [(binfull[:, :230], lx0 + X0), (binfull[:, 200:], lx0 + X0 + 200)]
    part_words = []
    for pimg, pox in parts:
        ws = tess_words(pimg, pox, ly0 + Y0, lang=TESS_LANG, tag=f'_{prefix}r{ri}')
        if not any(NUM_RE.match(w['text']) for w in ws):
            ws = ws + tess_words(pimg, pox, ly0 + Y0, psm=8, lang=TESS_LANG,
                                 tag=f'_{prefix}r{ri}')
        part_words.append(ws)
    rows.append({
        'line': li,
        'comp': c['id'],
        'bbox': [lx0 + X0, ly0 + Y0, lx0 + X1, ly0 + Y1],
        'text_bbox': [lx0 + lines[li]['x0'], ly0 + lines[li]['y0'],
                      lx0 + lines[li]['x1'], ly0 + lines[li]['y1']],
        'color': color,
        'parts': [
            {'words': pw,
             'text': ' '.join(w['text'] for w in sorted(pw, key=lambda w: w['x']))}
            for pw in part_words
        ],
    })
    vdraw.rectangle([X0, Y0, X1, Y1], outline=palette[ri % len(palette)], width=1)
    if ri % 10 == 0:
        print(f'  row {ri}/{len(line_comps)}')
vis.save(os.path.join(DATA, f'{prefix}-rows-vis.png'))
print('rows:', len(rows))

# ---------- per-table number-column detection happens after table grouping ----------
parent = list(range(len(rows)))


def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a


def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[ra] = rb


for i in range(len(rows)):
    for j in range(i + 1, len(rows)):
        bi, bj = rows[i]['bbox'], rows[j]['bbox']
        ovx = min(bi[2], bj[2]) - max(bi[0], bj[0])
        if ovx <= 0.4 * min(bi[2] - bi[0], bj[2] - bj[0]):
            continue
        ygap = max(bi[1], bj[1]) - min(bi[3], bj[3])
        if ygap < 60:
            union(i, j)
groups = {}
for i, r in enumerate(rows):
    groups.setdefault(find(i), []).append(r)
tables = []
for root, rs in groups.items():
    rs.sort(key=lambda r: r['bbox'][1])
    tables.append({'rows': rs})
tables.sort(key=lambda t: min(r['bbox'][0] for r in t['rows']))
print('tables:', len(tables))


def line_words_text(li):
    L = lines[li]
    y0 = max(0, L['y0'] - 3)
    y1 = min(PH, L['y1'] + 3)
    x0 = max(0, L['x0'] - 4)
    x1 = min(PW, L['x1'] + 4)
    binimg = np.where(dark[y0:y1, x0:x1] > 0, 0, 255).astype(np.uint8)
    ws = tess_words(binimg, lx0 + x0, ly0 + y0, lang=TESS_LANG, tag=f'_{prefix}w')
    ws.sort(key=lambda w: -w['x'])
    return ' '.join(w['text'] for w in ws)


white_lines = []
for li, L in enumerate(lines):
    if not any(min(L['y1'], c['y1']) - max(L['y0'], c['y']) > 0.4 * (L['y1'] - L['y0'])
               for c in comps):
        white_lines.append(li)

if lang == 'heb':
    CATEGORIES = [
        ('classroom', HB(0x05DB, 0x05D9, 0x05EA, 0x05D5, 0x05EA)),
        ('lab', HB(0x05DE, 0x05E2, 0x05D1, 0x05D3, 0x05D4)),
        ('seminar', HB(0x05E1, 0x05DE, 0x05D9, 0x05E0, 0x05E8)),
        ('storage', HB(0x05D0, 0x05D7, 0x05E1, 0x05D5, 0x05DF)),
        ('student', HB(0x05E1, 0x05D8, 0x05D5, 0x05D3, 0x05E0, 0x05D8)),
        ('meeting', HB(0x05D9, 0x05E9, 0x05D9, 0x05D1, 0x05D5, 0x05EA)),
        ('library', HB(0x05E1, 0x05E4, 0x05E8, 0x05D9, 0x05D4)),
        ('building', HB(0x05D1, 0x05E0, 0x05D9, 0x05D9, 0x05DF)),
    ]
else:
    CATEGORIES = [
        ('classroom', 'classroom'), ('lab', 'laboratory'), ('lab', 'lab'),
        ('teaching', 'teaching'), ('shelter', 'shelter'), ('library', 'library'),
        ('facility', 'facility'), ('building', 'building'),
    ]


def norm_txt(s):
    return ' '.join(''.join(ch for ch in w if ch.isalpha() or ch.isdigit())
                    for w in s.split()).lower()


import difflib


def classify(title, header):
    text = norm_txt(title + ' ' + header)
    for cat, kw in CATEGORIES:
        if kw in text:
            return cat
    best = ('other', 0.0)
    for cat, kw in CATEGORIES:
        r = difflib.SequenceMatcher(None, text, kw).ratio()
        if r > best[1]:
            best = (cat, r)
    return best[0] if best[1] > 0.55 else 'other'


final = []
for t in tables:
    rs = t['rows']
    # number-column detection: which part (0=left, 1=right) is mostly numeric
    n_left = sum(1 for r in rs if len(r['parts']) == 2 and NUM_RE.match(r['parts'][0]['text'].strip()))
    n_right = sum(1 for r in rs if len(r['parts']) == 2 and NUM_RE.match(r['parts'][1]['text'].strip()))
    num_side = 0 if n_left >= n_right else 1
    for r in rs:
        if len(r['parts']) == 2:
            num_part = r['parts'][num_side]['text'].strip()
            name_part = r['parts'][1 - num_side]
            name_ws = sorted(name_part['words'],
                             key=lambda w: -w['x'] if lang == 'heb' else w['x'])
            r['room'] = norm_num(num_part) if NUM_RE.match(num_part) else None
            r['room_raw'] = num_part
            r['name'] = ' '.join(w['text'] for w in name_ws)
            r['num_side'] = 'L' if num_side == 0 else 'R'
        else:
            ws = r['parts'][0]['words']
            name_ws = sorted(ws, key=lambda w: -w['x'] if lang == 'heb' else w['x'])
            r['room'] = None
            r['room_raw'] = None
            r['name'] = ' '.join(w['text'] for w in name_ws)
            r['num_side'] = None
    # titles/headers
    x0 = min(r['bbox'][0] for r in rs)
    x1 = max(r['bbox'][2] for r in rs)
    y_first = rs[0]['bbox'][1]
    cand = []
    for li in white_lines:
        L = lines[li]
        lx_0 = lx0 + L['x0']
        lx_1 = lx0 + L['x1']
        ov = min(lx_1, x1) - max(lx_0, x0)
        if ov <= 0:
            continue
        d = y_first - (ly0 + L['y1'])
        if 0 < d <= 100:
            cand.append((d, li))
    cand.sort()
    header = line_words_text(cand[0][1]) if cand else ''
    title = line_words_text(cand[1][1]) if len(cand) > 1 else ''
    # name voting per color group
    color_groups = {}
    for r in rs:
        key = tuple(r['color']) if r['color'] else None
        color_groups.setdefault(key, []).append(r)
    for key, grp in color_groups.items():
        names = [r['name'] for r in grp if r['name']]
        if not names:
            continue
        votes = Counter(norm_txt(n) for n in names)
        best_norm, cnt = votes.most_common(1)[0]
        cands = [n for n in names if norm_txt(n) == best_norm]
        rep = sorted(cands, key=len)[len(cands) // 2]
        for r in grp:
            if r['name']:
                r['name_voted'] = rep
    for r in rs:
        r.setdefault('name_voted', r['name'])
    final.append({'x0': x0, 'x1': x1, 'title': title, 'header': header,
                  'category': classify(title, header), 'rows': rs})

out = {'image': os.path.basename(img_path), 'lang': lang, 'W': W, 'H': H,
       'legend_right': legend_right, 'tables': final}
json.dump(out, open(os.path.join(DATA, f'{prefix}-tables.json'), 'w'),
          ensure_ascii=False, indent=1)
json.dump({'W': W, 'H': H, 'legend_right': legend_right},
          open(os.path.join(DATA, f'{prefix}-meta.json'), 'w'), indent=1)

print()
print('================ REVIEW DUMP ================')
for ti, t in enumerate(final):
    print(f"--- TABLE {ti}: x {t['x0']}-{t['x1']} cat={t['category']} "
          f"title={t['title']!r} header={t['header']!r} rows={len(t['rows'])}")
    for r in t['rows']:
        print(f"    room={r['room']!r:8s} raw={r['room_raw']!r:10s} "
              f"name={r['name']!r} voted={r['name_voted']!r} color={r['color']}")
print('done')
