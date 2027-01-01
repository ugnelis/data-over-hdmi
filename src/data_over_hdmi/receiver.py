"""Disk-backed reassembly of one transfer, independent of capture order."""

import logging
import time
from tempfile import TemporaryFile
from typing import BinaryIO, Iterable

import numpy as np

from .protocol import Packet, Transfer, file_digest, xor_into


class Receiver:
    def __init__(self, transfer: Transfer, data: BinaryIO, parity: BinaryIO):
        self.transfer = transfer
        self.data = data
        self.parity = parity
        # Allocate bookkeeping only for frames actually received.
        self.received: set[int] = set()
        self.pending: dict[int, int] = {}
        self.repaired = 0

    def _write(self, index: int, payload: bytes):
        self.data.seek(index * self.transfer.grid.capacity)
        self.data.write(payload[: self.transfer.length(index)])
        self.received.add(index)

    def _recover(self, start: int):
        t = self.transfer
        group = range(start, min(start + t.group, t.count))
        missing = [i for i in group if i not in self.received]
        if len(missing) > 1:
            return
        offset = self.pending.pop(start)
        capacity = t.grid.capacity
        self.parity.seek(offset)
        recovered = np.frombuffer(self.parity.read(capacity), dtype=np.uint8).copy()
        for i in group:
            if i != missing[0]:
                self.data.seek(i * capacity)
                xor_into(recovered, self.data.read(t.length(i)).ljust(capacity, b"\0"))
        self._write(missing[0], recovered.tobytes())
        self.repaired += 1

    def accept(self, packet: Packet):
        t = self.transfer
        if packet.transfer != t:
            return
        i = packet.index
        if packet.parity:
            if i in self.pending or all(
                k in self.received for k in range(i, min(i + t.group, t.count))
            ):
                return
            self.pending[i] = self.parity.seek(0, 2)
            self.parity.write(packet.payload)
        elif i not in self.received:
            self._write(i, packet.payload)
        else:
            return
        if t.group:
            start = i - i % t.group
            if start in self.pending:
                self._recover(start)


def assemble(transfer: Transfer, packets: Iterable[Packet], path):
    with path.open("w+b") as data, TemporaryFile(dir=path.parent) as parity:
        receiver = Receiver(transfer, data, parity)
        last_update = time.monotonic()
        for packet in packets:
            receiver.accept(packet)
            now = time.monotonic()
            if now - last_update >= 5:
                logging.info(
                    "Received %d of %d data frames (%d repaired)",
                    len(receiver.received),
                    transfer.count,
                    receiver.repaired,
                )
                last_update = now
            if len(receiver.received) == transfer.count:
                break
        else:
            missing = transfer.count - len(receiver.received)
            raise ValueError(
                f"Incomplete transfer. Missing {missing} of "
                f"{transfer.count} data frames"
            )
        if data.seek(0, 2) != transfer.size:
            raise ValueError("File size mismatch")
        data.seek(0)
        if file_digest(data) != transfer.digest:
            raise ValueError("SHA-256 mismatch")
        logging.info(
            "Verified SHA-256. Recovered %d frames with parity.", receiver.repaired
        )
