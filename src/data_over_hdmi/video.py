"""Map packets to monochrome video and recover the bit grid from a capture."""

from __future__ import annotations

import cv2
import numpy as np

from .fec import checks, repair
from .protocol import Grid, Packet


def render(packet: Packet) -> np.ndarray:
    grid = packet.transfer.grid
    # Some grids have a partial byte at the end. Leave those cells black.
    bits = np.zeros(grid.rows * grid.cols, dtype=np.uint8)
    body = packet.pack()
    raw = np.frombuffer(body + checks(body, grid.check_bytes), dtype=np.uint8)
    bits[: raw.size * 8] = np.unpackbits(raw)
    image = cv2.resize(
        bits.reshape(grid.rows, grid.cols) * 255,
        (grid.cols * grid.pixel, grid.rows * grid.pixel),
        interpolation=cv2.INTER_NEAREST,
    )
    frame = np.full((grid.height, grid.width), 255, np.uint8)
    b = grid.border
    frame[b:-b, b:-b] = 0
    frame[b : b + image.shape[0], b : b + image.shape[1]] = image
    return frame


def locate(gray: np.ndarray, threshold: int | None = None):
    """Use the continuous white outer border, ignoring padding and small specks."""
    if threshold is None:
        _, peak, _, _ = cv2.minMaxLoc(gray)
        threshold = round(peak * 0.68)
    mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)[1]
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
    if w < 100 or h < 100:
        return None
    return gray[y : y + h, x : x + w]


def sample(region: np.ndarray, grid: Grid, threshold: int | None) -> np.ndarray:
    """Average each cell, then compare in the same uint8 domain."""
    if region.shape != (grid.height, grid.width):
        region = cv2.resize(region, (grid.width, grid.height))
    b = grid.border
    cells = region[b : b + grid.rows * grid.pixel, b : b + grid.cols * grid.pixel]
    if grid.pixel > 1:
        cells = cv2.resize(cells, (grid.cols, grid.rows), interpolation=cv2.INTER_AREA)
    if threshold is None:
        # Keep the Otsu calculation and the comparison in the same integer domain.
        _, bits = cv2.threshold(cells, 0, 1, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        return bits.reshape(-1)
    return (cells > threshold).reshape(-1)


def read_packet(region: np.ndarray, grids: list[Grid], threshold: int | None):
    for grid in grids:
        bits = sample(region, grid, threshold)
        raw = np.packbits(bits[: bits.size // 8 * 8]).tobytes()
        body = raw[: -grid.check_bytes]
        packet = Packet.unpack(body, grid)
        if packet is None:
            corrected = repair(body, raw[-grid.check_bytes :])
            packet = Packet.unpack(corrected, grid)
        if packet is not None:
            return packet
    return None
