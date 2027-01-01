"""Integration tests exercise the real CLI and local video codecs."""

import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data_over_hdmi.decoder import convert_binary_video_to_file, main as decode_main
from src.data_over_hdmi.encoder import convert_file_to_binary_video

ROOT = Path(__file__).resolve().parents[1]


class VideoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.input = self.work / "sample input.bin"
        self.data = random.Random(1).randbytes(120_000)
        self.input.write_bytes(self.data)
        self.video = self.work / "video.avi"
        self.output = self.work / "received_sample input.bin"

    def cli(self, name, *args, success=True):
        result = subprocess.run(
            [sys.executable, ROOT / "src" / (name + ".py"), *args],
            cwd=self.work,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def test_lossless_cli_round_trip_no_clobber_and_debug(self):
        mkv = self.video.with_suffix(".mkv")
        self.cli(
            "encoder",
            "--input-file",
            self.input,
            "--output-video",
            mkv,
            "--fps",
            "12",
            "--pixel-size",
            "3",
            "--debug",
        )
        self.assertTrue((self.work / "video_debug/frame_00001.png").exists())
        self.cli("decoder", "--input-video", mkv)
        self.assertEqual(self.data, self.output.read_bytes())
        self.cli("decoder", "--input-video", mkv, success=False)
        self.cli("decoder", "--input-video", mkv, "--overwrite")
        self.assertEqual(self.data, self.output.read_bytes())

    def test_cli_errors_return_nonzero_and_never_report_success(self):
        message = self.cli(
            "encoder",
            "--input-file",
            self.input,
            "--output-video",
            "missing/dir.avi",
            success=False,
        )
        self.assertNotIn("Encoded", message)
        self.cli("decoder", "--input-video", "missing.mkv", success=False)
        self.assertFalse(self.output.exists())

    def test_module_entry_points_and_invalid_device(self):
        for module in ("encoder", "decoder"):
            result = subprocess.run(
                [sys.executable, "-m", "src.data_over_hdmi." + module, "--help"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("usage:", result.stdout)
        self.cli("decoder", "--device", "-1", success=False)

    @patch("src.data_over_hdmi.encoder.cv2.imwrite", return_value=False)
    def test_debug_export_failure(self, _):
        with self.assertRaisesRegex(OSError, "write"):
            convert_file_to_binary_video(self.input, self.video, debug=True)
        self.assertFalse(self.video.exists())

    @patch("sys.argv", ["decoder", "--device", "0"])
    @patch("sys.stderr")
    @patch("src.data_over_hdmi.decoder.cv2.VideoCapture")
    def test_interrupted_capture_releases_device(self, capture, _):
        capture.return_value.read.side_effect = KeyboardInterrupt
        with self.assertRaises(SystemExit) as exc:
            decode_main()
        self.assertEqual(exc.exception.code, 130)
        capture.return_value.release.assert_called_once()

    def test_all_video_containers(self):
        for suffix in (".avi", ".mkv", ".mp4"):
            with self.subTest(suffix=suffix):
                path = self.video.with_suffix(suffix)
                convert_file_to_binary_video(self.input, path)
                convert_binary_video_to_file(path, self.output, overwrite=True)
                self.assertEqual(self.data, self.output.read_bytes())

    @patch("src.data_over_hdmi.encoder.cv2.VideoWriter")
    def test_codec_unavailable_preserves_video(self, writer):
        self.video.write_bytes(b"old")
        writer.return_value.isOpened.return_value = False
        with self.assertRaisesRegex(OSError, "writer"):
            convert_file_to_binary_video(self.input, self.video, overwrite=True)
        writer.return_value.release.assert_called_once()
        self.assertEqual(self.video.read_bytes(), b"old")

    @patch("src.data_over_hdmi.encoder.cv2.VideoCapture")
    def test_bad_container_is_not_published(self, capture):
        cap = capture.return_value
        cap.grab.return_value = False
        with self.assertRaisesRegex(OSError, "readable"):
            convert_file_to_binary_video(self.input, self.video)
        cap.grab.return_value = True
        cap.get.return_value = 1
        with self.assertRaisesRegex(OSError, "Expected"):
            convert_file_to_binary_video(self.input, self.video)
        self.assertFalse(self.video.exists())

    def test_bad_arguments(self):
        for kwargs in (
            {"fps": 0},
            {"fps": float("nan")},
            {"pixel_size": 5},
            {"parity": -1},
        ):
            with self.assertRaises(ValueError):
                convert_file_to_binary_video(self.input, self.video, **kwargs)
        with self.assertRaises(ValueError):
            convert_file_to_binary_video(self.input, "bad.xyz")
        with self.assertRaisesRegex(ValueError, "dimensions"):
            convert_binary_video_to_file(self.video, frame_width=640)
        self.assertFalse(self.video.exists())

    def transcode(self, filters, *options):
        dest = self.work / "capture.avi"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                self.video,
                "-vf",
                filters,
                *options,
                dest,
            ],
            check=True,
            timeout=60,
        )
        return dest

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_ffmpeg_capture(self):
        convert_file_to_binary_video(self.input, self.video)
        for filters in (
            "fps=60",
            "select='not(eq(n,2))'",
            "tpad=start=3:color=black",
            "scale=1920:1080",
        ):
            with self.subTest(filters=filters):
                path = self.transcode(filters, "-c:v", "ffv1")
                convert_binary_video_to_file(path, self.output, overwrite=True)
                self.assertEqual(self.data, self.output.read_bytes())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_incomplete_video_rejected_by_cli(self):
        convert_file_to_binary_video(self.input, self.video)
        path = self.transcode("trim=end_frame=2", "-c:v", "ffv1")
        message = self.cli("decoder", "--input-video", path, success=False)
        self.assertIn("Missing", message)
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_padded_h264_capture(self):
        if b"libx264 " not in subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-encoders"]
        ):
            self.skipTest("FFmpeg lacks libx264")
        convert_file_to_binary_video(self.input, self.video)
        filters = (
            "colorspace=all=bt709:iall=bt709:fast=1,format=yuv420p,"
            "setrange=tv,pad=iw+46:ih+32:28:18:black"
        )
        for crf in ("0", "15", "23"):
            with self.subTest(crf=crf):
                path = self.transcode(
                    filters,
                    "-color_range",
                    "tv",
                    "-colorspace",
                    "bt709",
                    "-color_primaries",
                    "bt709",
                    "-color_trc",
                    "bt709",
                    "-c:v",
                    "libx264",
                    "-crf",
                    crf,
                )
                convert_binary_video_to_file(path, self.output, overwrite=True)
                self.assertEqual(self.data, self.output.read_bytes())


if __name__ == "__main__":
    unittest.main()
