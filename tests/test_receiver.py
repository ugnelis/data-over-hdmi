import hashlib
import io
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from src.data_over_hdmi.decoder import (
    capture_frames,
    convert_binary_video_to_file,
    decode_frames,
)
from src.data_over_hdmi.legacy import is_marker
from src.data_over_hdmi.protocol import Grid, Transfer, packets
from src.data_over_hdmi.receiver import assemble
from src.data_over_hdmi.storage import destination_for
from src.data_over_hdmi.video import render


def encode(data, grid=Grid(), group=8):
    t = Transfer(grid, "žinutė.bin", len(data), hashlib.sha256(data).digest(), group)
    return list(packets(io.BytesIO(data), t))


def legacy_frames(data, grid):
    """Build v1 frames independently of the new encoder, including padding bits."""
    name = b"old.bin"
    header = (
        len(data).to_bytes(4, "little")
        + bytes([len(name)])
        + name
        + hashlib.md5(data, usedforsecurity=False).digest()
    )
    marker = np.zeros((grid.height, grid.width), np.uint8)
    marker[::10, ::10] = 255
    yield marker
    bits = np.unpackbits(np.frombuffer(header + data, dtype=np.uint8))
    count = grid.rows * grid.cols
    bits = np.pad(bits, (0, -len(bits) % count))
    for block in bits.reshape(-1, grid.rows, grid.cols):
        image = np.repeat(np.repeat(block * 255, grid.pixel, 0), grid.pixel, 1)
        frame = np.full_like(marker, 255)
        b = grid.border
        frame[b : b + image.shape[0], b : b + image.shape[1]] = image
        yield frame
    yield np.full_like(marker, 255)
    yield np.full_like(marker, 255)


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "result"
        self.data = random.Random(2).randbytes(120_000)
        self.frames = [render(p) for p in encode(self.data)]

    def decode(self, frames, expected=None, **kwargs):
        path = decode_frames(frames, self.dest, **kwargs)
        self.assertEqual(path.read_bytes(), self.data if expected is None else expected)

    def test_repetitive_files_and_empty_file(self):
        for data in (b"", bytes(120_000), b"\xff" * 120_000, b"ab" * 60_000):
            self.decode(map(render, encode(data)), data, overwrite=True)

    def test_auto_resolution_and_pixel_size(self):
        for w, h in ((1280, 720), (1920, 1080)):
            for p in (1, 2, 3, 4):
                with self.subTest(width=w, pixel=p):
                    data = self.data[:10000]
                    frames = encode(data, Grid(w, h, pixel=p), group=0)
                    self.decode(map(render, frames), data, overwrite=True)

    def test_dropped_frame_every_position_with_parity_first(self):
        for i in range(len(self.frames) - 1):
            frames = self.frames[:i] + self.frames[i + 1 :]
            self.decode(reversed(frames), overwrite=True)

    def test_one_missing_per_group_including_short_group(self):
        frames = [
            render(p) for p in encode(self.data, group=2) if p.parity or p.index % 2
        ]
        self.decode(frames)

    def test_loop_duplicates_and_unrelated_packets(self):
        a, b, c, d, e, parity = self.frames
        other = render(encode(b"different")[0])
        self.decode([c] * 6 + [other, d, parity, parity, a, b])
        self.decode([b, c, d, e, a], overwrite=True)

    def test_unrecoverable_loss_preserves_existing_file(self):
        self.dest.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "Missing"):
            decode_frames(self.frames[2:], self.dest, overwrite=True)
        self.assertEqual(self.dest.read_bytes(), b"keep")
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])

    def test_pixel_damage_corrected_without_parity(self):
        for frame in self.frames:
            frame[10:12, 10:400] ^= 255
        self.decode(self.frames[:-1])

    def test_bad_frame_skipped_and_repaired_by_parity(self):
        self.frames[1][200:300, 100:500] ^= 255
        with self.assertRaisesRegex(ValueError, "Missing"):
            decode_frames(self.frames[:-1], self.dest)
        self.assertFalse(self.dest.exists())
        self.decode(self.frames)

    def test_sha_mismatch_despite_valid_packet_checksums(self):
        packets_ = encode(self.data)
        first = replace(packets_[0], payload=bytes(Grid().capacity))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            decode_frames(map(render, [first, *packets_[1:]]), self.dest)
        self.assertFalse(self.dest.exists())

    def test_black_white_lead_in_odd_padding_scaling_and_tv_range(self):
        black = np.zeros_like(self.frames[0])
        self.assertFalse(is_marker(black, Grid()))

        def transformed():
            yield black
            yield black + 255
            for frame in self.frames:
                scaled = cv2.resize(frame, (1920, 1080))
                tv = cv2.convertScaleAbs(scaled, alpha=219 / 255, beta=16)
                yield np.pad(tv, ((5, 33), (21, 42)))

        self.decode(transformed())

    def test_no_transfer_and_invalid_threshold(self):
        black = np.zeros_like(self.frames[0])
        with self.assertRaisesRegex(ValueError, "No valid transfer"):
            decode_frames([black, black + 255], self.dest)
        with self.assertRaisesRegex(ValueError, "threshold"):
            decode_frames(self.frames, self.dest, threshold=255)
        self.assertFalse(self.dest.exists())

    def test_low_contrast_and_manual_threshold(self):
        frames = [np.where(f, 112, 16).astype(np.uint8) for f in self.frames]
        self.decode(frames)
        self.decode(frames, threshold=70, overwrite=True)

    def test_legacy_truncation_and_size_limit(self):
        marker, first, *_ = list(legacy_frames(self.data, Grid()))
        for frames, message in (
            ([marker, marker], "header"),
            ([marker, np.zeros_like(first)], "border"),
            ([marker, first], "Incomplete"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                decode_frames(frames, self.dest)
        with self.assertRaisesRegex(ValueError, "size limit"):
            decode_frames([marker, first], self.dest, max_bytes=1000)
        self.assertFalse(self.dest.exists())

    def test_default_destination_with_very_long_filename(self):
        path = destination_for("x" * 255, None, None)
        self.assertEqual(path, Path("received_file"))

    def test_truncated_last_payload_detected_before_hash(self):
        packets_ = encode(self.data, group=0)
        packets_[-1] = replace(packets_[-1], payload=b"x")
        with self.assertRaisesRegex(ValueError, "size mismatch"):
            assemble(packets_[0].transfer, packets_, self.dest)

    @patch("src.data_over_hdmi.receiver.time.monotonic", side_effect=[0, 5, 6, 7, 8, 9])
    def test_long_capture_reports_progress(self, _):
        with self.assertLogs(level="INFO") as log:
            self.decode(self.frames)
        self.assertIn("Received 1 of 5", " ".join(log.output))

    def test_limits_and_overwrite_guard(self):
        with self.assertRaisesRegex(ValueError, "size limit"):
            decode_frames(self.frames, self.dest, max_bytes=1024)
        self.assertFalse(self.dest.exists())
        self.dest.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            decode_frames(self.frames, self.dest)
        with self.assertRaisesRegex(ValueError, "different files"):
            decode_frames(self.frames, self.dest, source=self.dest, overwrite=True)
        self.assertEqual(self.dest.read_bytes(), b"original")

    def test_legacy_and_invalid_legacy(self):
        for p in (2, 3, 4):
            grid = Grid(pixel=p)
            frames = list(legacy_frames(self.data, grid))
            self.decode(frames, grids=[grid], overwrite=True)
            frames[1][100:300, 100:300] ^= 255
            with self.assertRaisesRegex(ValueError, "MD5"):
                decode_frames(frames, self.dest, grids=[grid], overwrite=True)
            self.assertEqual(self.dest.read_bytes(), self.data)

    @patch("src.data_over_hdmi.decoder.cv2.VideoCapture")
    def test_capture_device_stops_and_releases(self, capture):
        cap = capture.return_value
        cap.read.side_effect = [
            (True, cv2.cvtColor(f, cv2.COLOR_GRAY2BGR)) for f in self.frames[:-1]
        ]
        convert_binary_video_to_file(0, self.dest)
        capture.assert_called_once_with(0)
        cap.release.assert_called_once()
        self.assertEqual(self.dest.read_bytes(), self.data)

    @patch("src.data_over_hdmi.decoder.time.monotonic", side_effect=[0, 5])
    def test_timeout(self, _):
        with self.assertRaisesRegex(ValueError, "timed out"):
            next(capture_frames(None, 1))


if __name__ == "__main__":
    unittest.main()
