#!/usr/bin/env python3
"""Shared helpers for poster OCR: color masks, components, line detection, tesseract."""
import os, shutil, subprocess
import numpy as np
import cv2
from PIL import Image

TEXT_THR = 115  # fixed text threshold: text is near-black, pastels are >= ~140

# Vendored tesseract (the sandbox's /usr is ephemeral; vendor/ persists in the
# workspace). scripts/setup_tesseract.sh installs it.
_TESS_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          '..', 'vendor', 'tessroot')
_TESS = os.path.join(_TESS_ROOT, 'usr', 'bin', 'tesseract')
if not os.path.exists(_TESS):
    _TESS = shutil.which('tesseract') or 'tesseract'
_TESS_ENV = dict(os.environ)
_TESS_ENV['LD_LIBRARY_PATH'] = os.path.join(
    _TESS_ROOT, 'usr', 'lib', 'x86_64-linux-gnu') + ':' + _TESS_ENV.get('LD_LIBRARY_PATH', '')
_TESS_ENV['TESSDATA_PREFIX'] = os.path.join(
    _TESS_ROOT, 'usr', 'share', 'tesseract-ocr', '5', 'tessdata')


def load(path):
    im = Image.open(path).convert('RGB')
    return im, np.asarray(im), im.size[0], im.size[1]


def colored_mask(rgb_arr):
    """Pastel color mask (excludes black text, white bg, saturated icons)."""
    mx = rgb_arr.max(axis=2).astype(np.int16)
    mn = rgb_arr.min(axis=2).astype(np.int16)
    mean = rgb_arr.mean(axis=2).astype(np.int16)
    return (((mx - mn) > 12) & ((mx - mn) < 130) & (mean > 110) & (mean < 248)).astype(np.uint8)


def solid_components(mask, min_area=300, min_w=12, min_h=12):
    """Connected components with text holes filled (external contours)."""
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    solid = np.zeros_like(mask)
    cv2.drawContours(solid, cnts, -1, 1, -1)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(solid, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area or w < min_w or h < min_h:
            continue
        out.append({'id': i, 'x': int(x), 'y': int(y), 'w': int(w), 'h': int(h),
                    'x1': int(x + w), 'y1': int(y + h), 'area': int(area),
                    'cx': float(cent[i][0]), 'cy': float(cent[i][1])})
    return out


def find_legend_right(arr, W, H):
    """Right edge of the legend panel: the largest x-gap between colored
    components in [0.35W, 0.55W] separates legend tables from map buildings."""
    y0 = int(H * 0.05)
    sub = arr[y0:, :int(W * 0.62)]
    comps = solid_components(colored_mask(sub), min_area=300)
    if not comps:
        return int(W * 0.435)
    ivs = sorted((c['x'], c['x1']) for c in comps)
    merged = []
    for a, b in ivs:
        if merged and a <= merged[-1][1] + 20:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    lo, hi = int(W * 0.35), int(W * 0.55)
    best_gap, best_at = 0, None
    for i in range(len(merged) - 1):
        g0 = max(merged[i][1], lo)
        g1 = min(merged[i + 1][0], hi)
        if g1 - g0 > best_gap:
            best_gap, best_at = g1 - g0, merged[i][1]
    if best_at is not None and best_gap >= 20:
        return best_at + 4
    return int(W * 0.435)


def otsu(gray):
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    sum_all = float(np.dot(np.arange(256), hist))
    w_b = 0.0
    sum_b = 0.0
    best, best_var = 127, -1.0
    for t in range(256):
        w_b += hist[t]
        if w_b <= 0:
            continue
        w_f = total - w_b
        if w_f <= 0:
            break
        sum_b += t * hist[t]
        var = w_b * w_f * (sum_b / w_b - (sum_all - sum_b) / w_f) ** 2
        if var > best_var:
            best_var, best = var, t
    return best


def profile_lines(dark, thr=25, merge=5, min_h=5, max_h=45):
    """Text lines from the per-y dark-pixel profile (robust to blob issues)."""
    PH = dark.shape[0]
    prof = dark.sum(axis=1).astype(float)
    prof_s = np.convolve(prof, np.ones(3) / 3, mode='same')
    bands = []
    inb = False
    for y in range(PH):
        if prof_s[y] > thr and not inb:
            y0 = y
            inb = True
        elif prof_s[y] <= thr and inb:
            bands.append((y0, y))
            inb = False
    if inb:
        bands.append((y0, PH))
    merged = []
    for b in bands:
        if merged and b[0] - merged[-1][1] < merge:
            merged[-1] = (merged[-1][0], b[1])
        else:
            merged.append((b[0], b[1]))
    lines = []
    for (y0, y1) in merged:
        if not (min_h <= y1 - y0 <= max_h):
            continue
        band = dark[y0:y1]
        xs = np.where(band.any(axis=0))[0]
        if len(xs) == 0:
            continue
        lines.append({'y0': int(y0), 'y1': int(y1),
                      'x0': int(xs.min()), 'x1': int(xs.max())})
    return lines


def tess_words(bin_img, ox, oy, psm=7, scale=5, lang='heb+eng', tag='_row'):
    """OCR a binarized crop; word boxes mapped back to original image coords."""
    if bin_img.size == 0 or bin_img.shape[0] < 4 or bin_img.shape[1] < 4:
        return []
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')
    pil = Image.fromarray(bin_img)
    big = pil.resize((pil.width * scale, pil.height * scale), Image.LANCZOS)
    tmp = os.path.join(data, tag + '.png')
    big.save(tmp)
    base = os.path.join(data, tag)
    subprocess.run([_TESS, tmp, base, '-l', lang, '--psm', str(psm), 'tsv'],
                   capture_output=True, text=True, env=_TESS_ENV)
    words = []
    tsv = base + '.tsv'
    if os.path.exists(tsv):
        with open(tsv) as f:
            ls = f.read().splitlines()
        for ln in ls[1:]:
            c = ln.split('\t')
            if len(c) < 12:
                continue
            try:
                x, y, w, h = int(c[6]), int(c[7]), int(c[8]), int(c[9])
                conf = float(c[10])
            except ValueError:
                continue
            txt = c[11].strip()
            if not txt:
                continue
            words.append({'text': txt, 'conf': conf,
                          'x': x / scale + ox, 'y': y / scale + oy,
                          'w': w / scale, 'h': h / scale})
    for p in (tmp, tsv, base + '-plain.txt'):
        if os.path.exists(p):
            os.remove(p)
    return words


def HB(*cps):
    """Build a Hebrew string from code points (no hand-typed Hebrew anywhere)."""
    return ''.join(chr(c) for c in cps)
