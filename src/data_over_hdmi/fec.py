"""Interleaved Hamming(255, 247) codes, one per stripe and bit plane.

Consecutive bytes belong to different stripes. A burst up to the stripe
count can be repaired even if every bit of those bytes flips. The packet
CRC must still pass because multiple errors can produce a false correction.
"""

import numpy as np

# Powers of two identify the eight check bits in a Hamming codeword.
LABELS = np.array([i for i in range(1, 256) if i & (i - 1)])
DATA_ROW = np.full(256, -1, dtype=np.int32)
DATA_ROW[LABELS] = np.arange(len(LABELS))
CHECKS = [np.flatnonzero(LABELS & (1 << bit)) for bit in range(8)]


def check_size(frame_bytes: int) -> int:
    return 8 * ((frame_bytes + 254) // 255)


def checks(data: bytes, size: int) -> bytes:
    stripes = size // 8
    padded = data.ljust(247 * stripes, b"\0")
    rows = np.frombuffer(padded, dtype=np.uint8).reshape(247, stripes)
    return b"".join(
        np.bitwise_xor.reduce(rows[idx], axis=0).tobytes() for idx in CHECKS
    )


def repair(data: bytes, check_bytes: bytes) -> bytes:
    size = len(check_bytes)
    stripes = size // 8
    expected = np.frombuffer(checks(data, size), dtype=np.uint8)
    syndrome = expected ^ np.frombuffer(check_bytes, dtype=np.uint8)
    # Each bit plane's eight parity differences give its erroneous row label.
    planes = np.unpackbits(syndrome.reshape(8, stripes, 1), axis=2)
    labels = np.packbits(planes, axis=0, bitorder="little")[0]
    indices = DATA_ROW[labels] * stripes + np.arange(stripes)[:, None]
    valid = (indices >= 0) & (indices < len(data))
    masks = np.broadcast_to(
        np.array([128 >> i for i in range(8)], np.uint8), indices.shape
    )
    result = np.frombuffer(data, dtype=np.uint8).copy()
    np.bitwise_xor.at(result, indices[valid], masks[valid])
    return result.tobytes()
