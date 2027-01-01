import hashlib
import io
import random
import unittest
from dataclasses import replace

from src.data_over_hdmi.fec import checks, repair
from src.data_over_hdmi.protocol import Grid, Packet, Transfer, packets


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid()
        self.source = random.Random(12).randbytes(120_000)
        self.transfer = Transfer(
            self.grid,
            "žinutė.bin",
            len(self.source),
            hashlib.sha256(self.source).digest(),
        )

    def test_packets_round_trip_and_reject_corruption(self):
        frames = list(packets(io.BytesIO(self.source), self.transfer))
        self.assertEqual(len(frames), self.transfer.count + 1)
        self.assertTrue(frames[-1].parity)
        self.assertEqual(frames[-1].index, 0)
        for packet in frames:
            raw = packet.pack()
            self.assertEqual(Packet.unpack(raw, self.grid), packet)
            for offset in (0, 5, 400, -1):
                damaged = bytearray(raw)
                damaged[offset] ^= 1
                self.assertIsNone(Packet.unpack(bytes(damaged), self.grid))
            self.assertIsNone(Packet.unpack(raw[:-1], self.grid))

    def test_repair_bursts_covering_all_bit_planes(self):
        for pixel in range(1, 5):
            grid = Grid(pixel=pixel)
            length = grid.rows * grid.cols // 8 - grid.check_bytes
            data = self.source[:length]
            check_bytes = checks(data, grid.check_bytes)
            burst = grid.check_bytes // 8
            for start in (0, length // 2, length - burst):
                damaged = bytearray(data)
                for i in range(start, start + burst):
                    damaged[i] ^= 255
                self.assertEqual(repair(bytes(damaged), check_bytes), data)

    def test_large_size_and_filename_limits(self):
        transfer = replace(self.transfer, size=2**32 + 10, name="a" * 255)
        packet = Packet(transfer, transfer.count - 1, False, bytes(self.grid.capacity))
        self.assertEqual(Packet.unpack(packet.pack(), self.grid), packet)
        for name in ("", "é" * 128, ".", "..", "a/b", "a\\b", "C:x", "a\0b", "hi\n"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                replace(transfer, name=name)
        for group in (-1, 65):
            with self.assertRaises(ValueError):
                replace(transfer, group=group)
        with self.assertRaises(ValueError):
            replace(transfer, size=2**32 * self.grid.capacity + 1)

    def test_invalid_grid_and_packet_indices(self):
        for grid_args in ({"width": 123}, {"width": 40, "height": 40}):
            with self.assertRaises(ValueError):
                Grid(**grid_args)
        for index, parity in ((1, True), (self.transfer.count, False)):
            packet = Packet(self.transfer, index, parity, bytes(self.grid.capacity))
            self.assertIsNone(Packet.unpack(packet.pack(), self.grid))

    def test_bounded_reads_and_changed_file(self):
        stream = io.BytesIO(self.source)
        frames = packets(stream, self.transfer)
        next(frames)
        self.assertEqual(stream.tell(), self.grid.capacity)
        for data in (self.source[:-1], self.source + b"x", bytes(len(self.source))):
            with self.assertRaisesRegex(ValueError, "changed"):
                list(packets(io.BytesIO(data), self.transfer))

    def test_exact_capacity_and_final_short_group(self):
        for size in (0, 1, self.grid.capacity, self.grid.capacity * 2 + 1):
            t = replace(
                self.transfer,
                size=size,
                group=2,
                digest=hashlib.sha256(self.source[:size]).digest(),
            )
            frames = list(packets(io.BytesIO(self.source[:size]), t))
            self.assertEqual(len(frames), t.count + (t.count + 1) // 2)
            self.assertEqual(sum(t.length(i) for i in range(t.count)), size)


if __name__ == "__main__":
    unittest.main()
