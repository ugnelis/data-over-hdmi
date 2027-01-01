"""Receive a 1080p transfer from a named Windows DirectShow capture card."""

import argparse
import logging
import subprocess
import time

import numpy as np

from data_over_hdmi.decoder import candidate_grids, decode_frames


def frames(stream, timeout):
    start = time.monotonic()
    while True:
        if timeout and time.monotonic() - start >= timeout:
            raise ValueError("Capture timed out")
        raw = stream.read(1920 * 1080)
        if len(raw) != 1920 * 1080:
            raise OSError(
                "Capture stopped. Check the device name and close other capture apps."
            )
        yield np.frombuffer(raw, dtype=np.uint8).reshape(1080, 1920)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--card", default="USB Capture HDMI")
    parser.add_argument("--timeout", type=int, default=300, help="Seconds, 0 to wait")
    parser.add_argument("--output-file")
    parser.add_argument(
        "--capture-fps",
        choices=("30", "60"),
        default="60",
        help="60 requests 59.94 fps",
    )
    args = parser.parse_args()
    if args.timeout < 0:
        parser.error("Timeout must be nonnegative")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    command = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-f",
        "dshow",
        "-video_size",
        "1920x1080",
        "-framerate",
        "60000/1001" if args.capture_fps == "60" else "30",
        "-i",
        f"video={args.card}",
        "-an",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    logging.info("Waiting on %s", args.card)
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE) as capture:
            try:
                dest = decode_frames(
                    frames(capture.stdout, args.timeout),
                    args.output_file,
                    grids=candidate_grids(1920, 1080),
                    legacy=False,
                )
            finally:
                capture.terminate()
                capture.wait()
        logging.info("Saved verified file to %s", dest)
    except KeyboardInterrupt:
        parser.exit(130, "Capture interrupted.\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Capture failed. {error}\n")


if __name__ == "__main__":
    main()
