"""Version 2 wire format. One fixed-size, independently verifiable packet per frame."""

import hashlib
import struct
import zlib
from dataclasses import dataclass
from typing import BinaryIO, Iterator

import numpy as np

from .fec import check_size

MAGIC = b"DHD2"
# Magic, parity flag, block size, group size, name length, index, size, SHA-256, name
HEADER = struct.Struct("<4sBBBBIQ32s255s")
CRC = struct.Struct("<I")
DEFAULT_GROUP = 8
DEFAULT_PIXEL_SIZE = 2
DEFAULT_FPS = 10
RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080)}


@dataclass(frozen=True)
class Grid:
    width: int = 1280
    height: int = 720
    border: int = 10
    pixel: int = DEFAULT_PIXEL_SIZE

    def __post_init__(self):
        if self.pixel not in range(1, 5) or self.border < 1:
            raise ValueError("Invalid pixel size or border")
        if self.width % 2 or self.height % 2 or min(self.rows, self.cols) < 1:
            raise ValueError("Expected positive, even video dimensions")
        if self.capacity < 1:
            raise ValueError("Grid too small for packet header")

    @property
    def rows(self):
        return (self.height - 2 * self.border) // self.pixel

    @property
    def cols(self):
        return (self.width - 2 * self.border) // self.pixel

    @property
    def check_bytes(self):
        return check_size(self.rows * self.cols // 8)

    @property
    def capacity(self):
        return self.rows * self.cols // 8 - self.check_bytes - HEADER.size - CRC.size


def file_digest(stream: BinaryIO) -> bytes:
    digest = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        digest.update(block)
    return digest.digest()


def validate_filename(name: str):
    if (
        not 1 <= len(name.encode("utf-8")) <= 255
        or name.endswith((" ", "."))
        or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
    ):
        raise ValueError("Expected a safe filename of 1–255 UTF-8 bytes")


@dataclass(frozen=True)
class Transfer:
    grid: Grid
    name: str
    size: int
    digest: bytes
    group: int = DEFAULT_GROUP

    def __post_init__(self):
        validate_filename(self.name)
        if not 0 <= self.group <= 64:
            raise ValueError("Parity group must be 0–64")
        if self.size < 0 or self.count > 2**32 or len(self.digest) != 32:
            raise ValueError("Invalid transfer size or digest")

    @property
    def count(self):
        capacity = self.grid.capacity
        return max(1, (self.size + capacity - 1) // capacity)

    def length(self, index):
        return min(self.grid.capacity, self.size - index * self.grid.capacity)


@dataclass(frozen=True)
class Packet:
    transfer: Transfer
    index: int
    parity: bool
    payload: bytes

    def pack(self) -> bytes:
        t = self.transfer
        name = t.name.encode("utf-8")
        header = HEADER.pack(
            MAGIC,
            self.parity,
            t.grid.pixel,
            t.group,
            len(name),
            self.index,
            t.size,
            t.digest,
            name,
        )
        body = header + self.payload
        return body + CRC.pack(zlib.crc32(body))

    @classmethod
    def unpack(cls, raw: bytes, grid: Grid):
        if len(raw) != grid.capacity + HEADER.size + CRC.size or not raw.startswith(
            MAGIC
        ):
            return None
        body = raw[: -CRC.size]
        if zlib.crc32(body) != CRC.unpack_from(raw, len(body))[0]:
            return None
        _, flag, pixel, group, n, index, size, digest, name = HEADER.unpack_from(body)
        if flag > 1 or pixel != grid.pixel or (flag and (not group or index % group)):
            return None
        transfer = Transfer(grid, name[:n].decode("utf-8"), size, digest, group)
        if index >= transfer.count:
            return None
        return cls(transfer, index, bool(flag), body[HEADER.size :])


def xor_into(buffer: np.ndarray, payload: bytes):
    buffer ^= np.frombuffer(payload, dtype=np.uint8)


def packets(source: BinaryIO, transfer: Transfer) -> Iterator[Packet]:
    """Stream data and optional XOR parity, including a final short group."""
    capacity = transfer.grid.capacity
    parity = np.zeros(capacity, dtype=np.uint8)
    digest = hashlib.sha256()
    for i in range(transfer.count):
        data = source.read(transfer.length(i))
        if len(data) != transfer.length(i):
            raise ValueError("File changed during encoding")
        digest.update(data)
        payload = data.ljust(capacity, b"\0")
        yield Packet(transfer, i, False, payload)
        if transfer.group:
            xor_into(parity, payload)
            if (i + 1) % transfer.group == 0 or i + 1 == transfer.count:
                yield Packet(transfer, i - i % transfer.group, True, parity.tobytes())
                parity.fill(0)
    if source.read(1) or digest.digest() != transfer.digest:
        raise ValueError("File changed during encoding")
