"""Read the old unnumbered format from a complete, single-rate recording."""

import hashlib

import cv2
import numpy as np

from .protocol import Grid, validate_filename
from .storage import destination_for, staged_output
from .video import locate, sample


def is_marker(gray: np.ndarray, grid: Grid):
    # The v1 marker has isolated white points, spaced every 10 pixels.
    if cv2.mean(gray)[0] > 35:
        return False
    mask = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)[1]
    x, y, w, h = cv2.boundingRect(mask)
    if abs(w - grid.width) > 10 or abs(h - grid.height) > 10:
        return False
    region = gray[y : y + grid.height, x : x + grid.width]
    return (
        region.shape == (grid.height, grid.width)
        and region[::10, ::10].mean() > 160
        and region[5::10, 5::10].mean() < 60
    )


def chunks(frames, grid, threshold):
    # Old grids can end mid-byte. Carry those bits across frame boundaries.
    carry = np.empty(0, dtype=bool)
    for gray in frames:
        if is_marker(gray, grid):
            continue
        region = locate(gray)
        if region is None:
            raise ValueError("Missing legacy frame border")
        bits = np.concatenate((carry, sample(region, grid, threshold)))
        end = bits.size // 8 * 8
        yield np.packbits(bits[:end]).tobytes()
        carry = bits[end:].copy()


def decode_legacy(frames, grid, threshold, max_bytes, source, output_file, overwrite):
    # Uniform legacy payloads have no second cluster for Otsu to detect.
    stream = chunks(frames, grid, 128 if threshold is None else threshold)
    first = next(stream, b"")
    if len(first) < 21 or len(first) < 21 + first[4]:
        raise ValueError("Incomplete legacy header")
    size = int.from_bytes(first[:4], "little")
    if size > max_bytes:
        raise ValueError("Legacy file exceeds size limit")
    offset = 5 + first[4]
    name = first[5:offset].decode("utf-8")
    validate_filename(name)
    expected = first[offset : offset + 16]
    dest = destination_for(name, output_file, source)
    digest = hashlib.md5(usedforsecurity=False)
    remaining = size
    with staged_output(dest, overwrite) as path, path.open("wb") as file:
        block = first[offset + 16 :]
        while remaining:
            if not block:
                raise ValueError("Incomplete legacy transfer")
            data = block[:remaining]
            digest.update(data)
            file.write(data)
            remaining -= len(data)
            if remaining:
                block = next(stream, b"")
        if digest.digest() != expected:
            raise ValueError("Legacy MD5 mismatch")
    return dest
