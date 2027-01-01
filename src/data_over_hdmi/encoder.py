"""Encode a file as an indexed, recoverable video."""

import argparse
import logging
import math
import os
from pathlib import Path

import cv2

from .protocol import (
    DEFAULT_FPS,
    DEFAULT_GROUP,
    DEFAULT_PIXEL_SIZE,
    RESOLUTIONS,
    Grid,
    Transfer,
    file_digest,
    packets,
)
from .storage import destination_for, staged_output
from .video import render


def write_video(path: Path, frames, grid: Grid, fps: float, debug_dir=None):
    codec = "mp4v" if path.suffix.lower() == ".mp4" else "FFV1"
    if codec == "mp4v":
        logging.warning("MP4 is lossy. Use MKV or AVI for lossless video.")
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*codec),
        fps,
        (grid.width, grid.height),
        False,
    )
    count = 0
    try:
        if not writer.isOpened():
            raise OSError(f"Cannot open video writer for {codec}")
        for count, frame in enumerate(frames, 1):
            writer.write(frame)
            if debug_dir:
                png = debug_dir / f"frame_{count:05d}.png"
                if not cv2.imwrite(str(png), frame):
                    raise OSError(f"Could not write {png}")
    finally:
        writer.release()

    # VideoWriter.write() has no success result. Check the finalized container.
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened() or not cap.grab():
            raise OSError("Video writer produced no readable video")
        reported = round(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if reported > 0 and reported != count:
            raise OSError(f"Expected {count} video frames, got {reported}")
    finally:
        cap.release()
    return count


def convert_file_to_binary_video(
    input_file,
    output_video,
    frame_width=1280,
    frame_height=720,
    border_size=10,
    pixel_size=DEFAULT_PIXEL_SIZE,
    *,
    fps=DEFAULT_FPS,
    parity=DEFAULT_GROUP,
    debug=False,
    overwrite=False,
):
    source = Path(input_file)
    dest = destination_for("", output_video, source)
    if dest.suffix.lower() not in (".avi", ".mkv", ".mp4"):
        raise ValueError("Output must be an AVI, MKV or MP4 video")
    if not math.isfinite(fps) or not 0 < fps <= 240:
        raise ValueError("FPS must be positive and at most 240")
    grid = Grid(frame_width, frame_height, border_size, pixel_size)
    with staged_output(dest, overwrite) as path, source.open("rb") as f:
        size = os.fstat(f.fileno()).st_size
        digest = file_digest(f)
        f.seek(0)
        transfer = Transfer(grid, source.name, size, digest, parity)
        debug_dir = None
        if debug:
            debug_dir = dest.with_name(dest.stem + "_debug")
            debug_dir.mkdir()
        frames = (render(packet) for packet in packets(f, transfer))
        count = write_video(path, frames, grid, fps, debug_dir)
    logging.info("Encoded %d bytes in %d frames to %s", size, count, dest)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-file", required=True)
    parser.add_argument("--output-video", required=True)
    parser.add_argument("--resolution", choices=RESOLUTIONS, default="720p")
    parser.add_argument(
        "--pixel-size", type=int, choices=range(1, 5), default=DEFAULT_PIXEL_SIZE
    )
    parser.add_argument("--fps", type=float, default=DEFAULT_FPS)
    parser.add_argument(
        "--parity",
        type=int,
        default=DEFAULT_GROUP,
        help="One recovery frame per N data frames (0 disables, max 64)",
    )
    parser.add_argument("--debug", action="store_true", help="Also save frame PNGs")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        convert_file_to_binary_video(
            args.input_file,
            args.output_video,
            *RESOLUTIONS[args.resolution],
            pixel_size=args.pixel_size,
            fps=args.fps,
            parity=args.parity,
            debug=args.debug,
            overwrite=args.overwrite,
        )
    except (ValueError, OSError, cv2.error) as error:
        parser.exit(1, f"Encoding failed. {error}\n")


if __name__ == "__main__":
    main()
