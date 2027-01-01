"""Recover a file from a video or live capture device."""

import argparse
import logging
import time

import cv2

from .legacy import decode_legacy, is_marker
from .protocol import DEFAULT_PIXEL_SIZE, RESOLUTIONS, Grid
from .receiver import assemble
from .storage import destination_for, staged_output
from .video import locate, read_packet

DEFAULT_MAX_BYTES = 16 * 1024**3


def candidate_grids(width=None, height=None, border=10, pixel_size=None):
    if (width is None) != (height is None):
        raise ValueError("Provide both video dimensions")
    sizes = RESOLUTIONS.values() if width is None else [(width, height)]
    pixels = (DEFAULT_PIXEL_SIZE, 1, 3, 4) if pixel_size is None else (pixel_size,)
    return [Grid(w, h, border, p) for w, h in sizes for p in pixels]


def capture_frames(cap, timeout):
    start = time.monotonic()
    while True:
        if timeout and time.monotonic() - start > timeout:
            raise ValueError("Capture timed out")
        ok, frame = cap.read()
        if not ok:
            return
        yield cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def remaining_packets(frames, first, threshold):
    yield first
    grids = [first.transfer.grid]
    for gray in frames:
        region = locate(gray, threshold)
        if region is not None:
            packet = read_packet(region, grids, threshold)
            if packet is not None:
                yield packet


def decode_frames(
    frames,
    output_file=None,
    *,
    source=None,
    grids=None,
    threshold=None,
    max_bytes=DEFAULT_MAX_BYTES,
    overwrite=False,
    legacy=True,
):
    """Lock onto the first valid transfer, and collect it across playback loops."""
    if (threshold is not None and not 0 <= threshold < 255) or max_bytes < 0:
        raise ValueError("Invalid threshold or file size limit")
    if grids is None:
        grids = candidate_grids()
    frames = iter(frames)
    for gray in frames:
        region = locate(gray, threshold)
        if region is None:
            if legacy:
                for grid in grids:
                    if is_marker(gray, grid):
                        logging.info("Detected legacy video")
                        return decode_legacy(
                            frames,
                            grid,
                            threshold,
                            max_bytes,
                            source,
                            output_file,
                            overwrite,
                        )
            continue
        first = read_packet(region, grids, threshold)
        if first is None:
            continue
        transfer = first.transfer
        if transfer.size > max_bytes:
            raise ValueError("File exceeds size limit")
        dest = destination_for(transfer.name, output_file, source)
        logging.info(
            "Receiving %d bytes in %d data frames, pixel size %d",
            transfer.size,
            transfer.count,
            transfer.grid.pixel,
        )
        with staged_output(dest, overwrite) as path:
            assemble(transfer, remaining_packets(frames, first, threshold), path)
        return dest
    raise ValueError("No valid transfer found")


def convert_binary_video_to_file(
    input_video,
    output_file=None,
    border_size=10,
    threshold=None,
    frame_width=None,
    frame_height=None,
    pixel_size=None,
    *,
    max_bytes=DEFAULT_MAX_BYTES,
    overwrite=False,
    timeout=0,
    legacy=True,
):
    grids = candidate_grids(frame_width, frame_height, border_size, pixel_size)
    live = isinstance(input_video, int)
    cap = cv2.VideoCapture(input_video if live else str(input_video))
    try:
        if not cap.isOpened():
            raise OSError(f"Cannot open video source {input_video}")
        if live:
            logging.info("Waiting for a transfer on capture device %d", input_video)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, grids[0].width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, grids[0].height)
        dest = decode_frames(
            capture_frames(cap, timeout),
            output_file,
            source=None if live else input_video,
            grids=grids,
            threshold=threshold,
            max_bytes=max_bytes,
            overwrite=overwrite,
            legacy=legacy,
        )
        logging.info("Saved verified file to %s", dest)
        return dest
    finally:
        cap.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input-video")
    source.add_argument("--device", type=int, help="OpenCV capture device index")
    parser.add_argument("--output-file")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--resolution", choices=RESOLUTIONS, help="Default: auto")
    parser.add_argument(
        "--pixel-size", type=int, choices=range(1, 5), help="Default: auto"
    )
    parser.add_argument(
        "--threshold", type=int, help="Override automatic threshold (0–254)"
    )
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    parser.add_argument("--timeout", type=int, default=0, help="Seconds, 0 to wait")
    parser.add_argument("--no-legacy", action="store_true")
    args = parser.parse_args()
    if args.timeout < 0 or (args.device is not None and args.device < 0):
        parser.error("Timeout and capture device must be nonnegative")
    width, height = RESOLUTIONS.get(args.resolution, (None, None))
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        convert_binary_video_to_file(
            args.device if args.device is not None else args.input_video,
            args.output_file,
            threshold=args.threshold,
            frame_width=width,
            frame_height=height,
            pixel_size=args.pixel_size,
            max_bytes=args.max_bytes,
            overwrite=args.overwrite,
            timeout=args.timeout,
            legacy=not args.no_legacy,
        )
    except KeyboardInterrupt:
        parser.exit(130, "Decoding interrupted.\n")
    except (ValueError, OSError, cv2.error) as error:
        parser.exit(1, f"Decoding failed. {error}\n")


if __name__ == "__main__":
    main()
