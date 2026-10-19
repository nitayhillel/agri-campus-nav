#!/usr/bin/env python3
"""Tiny PNG reader/writer for the ground-cover rasters.

The walkability stage ships two rasters in the repo: the raw imagery
classification (`data/imagery-groundcover.png`, one byte per pixel = class) and
the router's final decision (`public/data/groundcover.png`, RGBA overlay for the
review page). Both are written here with **filter type 0 on every row** and no
interlacing, so `tests/png.mjs` can decode them with `zlib` alone — no image
dependencies in the JS test, and the test reads exactly the bytes that ship.

Only the small subset of PNG this project writes is supported: 8-bit grayscale
or 8-bit RGBA, non-interlaced. The reader accepts all five filter types in case
an image was re-saved by another tool.
"""
import struct
import zlib

import numpy as np


def _chunk(tag, payload):
    return (struct.pack('>I', len(payload)) + tag + payload
            + struct.pack('>I', zlib.crc32(tag + payload) & 0xFFFFFFFF))


def _write(path, width, height, color_type, raw):
    """raw: bytes of unfiltered scanlines (row-major, no filter bytes)."""
    stride = len(raw) // height
    filtered = b''.join(b'\x00' + raw[y * stride:(y + 1) * stride] for y in range(height))
    ihdr = struct.pack('>IIBBBBB', width, height, 8, color_type, 0, 0, 0)
    data = (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr)
            + _chunk(b'IDAT', zlib.compress(filtered, 9)) + _chunk(b'IEND', b''))
    with open(path, 'wb') as fh:
        fh.write(data)


def write_gray_png(path, arr):
    """8-bit grayscale PNG from a uint8 HxW array."""
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    _write(path, arr.shape[1], arr.shape[0], 0, arr.tobytes())


def write_rgba_png(path, arr):
    """8-bit RGBA PNG from a uint8 HxWx4 array."""
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    _write(path, arr.shape[1], arr.shape[0], 6, arr.tobytes())


def read_gray_png(path):
    """Read an 8-bit grayscale PNG into a uint8 HxW array (all filters)."""
    with open(path, 'rb') as fh:
        blob = fh.read()
    if blob[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, width, height, color_type, idat = 8, None, None, None, []
    while pos < len(blob):
        (length,) = struct.unpack('>I', blob[pos:pos + 4])
        tag = blob[pos + 4:pos + 8]
        payload = blob[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b'IHDR':
            width, height, depth, color_type, _comp, _filt, interlace = struct.unpack('>IIBBBBB', payload)
            if depth != 8 or color_type != 0 or interlace:
                raise ValueError(f'{path}: expected 8-bit grayscale, non-interlaced '
                                 f'(depth {depth}, colour type {color_type}, interlace {interlace})')
        elif tag == b'IDAT':
            idat.append(payload)
        elif tag == b'IEND':
            break
    raw = zlib.decompress(b''.join(idat))
    stride = width
    out = np.zeros((height, width), np.uint8)
    prev = np.zeros(stride, np.int32)
    for y in range(height):
        ftype = raw[y * (stride + 1)]
        row = np.frombuffer(raw, np.uint8, stride, y * (stride + 1) + 1).astype(np.int32)
        if ftype == 0:
            cur = row
        elif ftype == 1:                       # Sub
            cur = row.copy()
            for x in range(1, stride):
                cur[x] = (cur[x] + cur[x - 1]) & 0xFF
        elif ftype == 2:                       # Up
            cur = (row + prev) & 0xFF
        elif ftype == 3:                       # Average
            cur = row.copy()
            for x in range(stride):
                left = cur[x - 1] if x else 0
                cur[x] = (cur[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:                       # Paeth
            cur = row.copy()
            for x in range(stride):
                a = cur[x - 1] if x else 0
                b = prev[x]
                c = prev[x - 1] if x else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[x] = (cur[x] + pred) & 0xFF
        else:
            raise ValueError(f'{path}: unknown PNG filter {ftype} on row {y}')
        out[y] = cur.astype(np.uint8)
        prev = cur
    return out


def read_rgba_png(path):
    """Read an 8-bit RGBA PNG into a uint8 HxWx4 array (all filters)."""
    with open(path, 'rb') as fh:
        blob = fh.read()
    if blob[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, width, height, idat = 8, None, None, []
    while pos < len(blob):
        (length,) = struct.unpack('>I', blob[pos:pos + 4])
        tag = blob[pos + 4:pos + 8]
        payload = blob[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b'IHDR':
            width, height, depth, color_type, _c, _f, interlace = struct.unpack('>IIBBBBB', payload)
            if depth != 8 or color_type != 6 or interlace:
                raise ValueError(f'{path}: expected 8-bit RGBA, non-interlaced')
        elif tag == b'IDAT':
            idat.append(payload)
        elif tag == b'IEND':
            break
    raw = zlib.decompress(b''.join(idat))
    stride = width * 4
    out = np.zeros((height, width, 4), np.uint8)
    prev = np.zeros(stride, np.int32)
    for y in range(height):
        ftype = raw[y * (stride + 1)]
        row = np.frombuffer(raw, np.uint8, stride, y * (stride + 1) + 1).astype(np.int32)
        if ftype == 0:
            cur = row
        elif ftype == 1:
            cur = row.copy()
            for x in range(4, stride):
                cur[x] = (cur[x] + cur[x - 4]) & 0xFF
        elif ftype == 2:
            cur = (row + prev) & 0xFF
        elif ftype == 3:
            cur = row.copy()
            for x in range(stride):
                left = cur[x - 4] if x >= 4 else 0
                cur[x] = (cur[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:
            cur = row.copy()
            for x in range(stride):
                a = cur[x - 4] if x >= 4 else 0
                b = prev[x]
                c = prev[x - 4] if x >= 4 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[x] = (cur[x] + pred) & 0xFF
        else:
            raise ValueError(f'{path}: unknown PNG filter {ftype} on row {y}')
        out[y] = cur.astype(np.uint8).reshape(width, 4)
        prev = cur
    return out
