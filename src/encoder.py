import logging
from argparse import ArgumentParser

import numpy as np
import cv2
import datetime
import os
import hashlib

# Constants
DEFAULT_FRAME_WIDTH = 1280
DEFAULT_FRAME_HEIGHT = 720
DEFAULT_BORDER_SIZE = 10
DEFAULT_FPS = 5
DEFAULT_PIXEL_SIZE = 2  # Each data bit is represented by a PIXEL_SIZE x PIXEL_SIZE block # noqa: E501
CHECKERBOARD_PATTERN_SIZE = 10
FILE_SIZE_HEADER_LENGTH = 4
MD5_HASH_LENGTH = 16
CHUNK_SIZE = 8192
END_MARKER_REPEAT_COUNT = 4


def calculate_file_hash(file_path):
    """Calculate MD5 hash of a file."""
    with open(file_path, "rb") as f:
        file_hash = hashlib.md5()
        while chunk := f.read(CHUNK_SIZE):
            file_hash.update(chunk)
    return file_hash


def create_file_header(filename, file_size, file_hash):
    """Create the file header containing size, filename, and hash."""
    filename_bytes = filename.encode("utf-8")
    filename_header = bytes([len(filename_bytes)]) + filename_bytes
    file_size_header = np.array([file_size], dtype=np.uint32).tobytes()
    file_hash_header = file_hash.digest()
    return file_size_header + filename_header + file_hash_header


def create_binary_frames(
        data_array,
        frame_width,
        frame_height,
        border_size,
        pixel_size):
    """Convert binary data array into frames with borders."""
    # Convert the data to binary (0s and 1s)
    binary_data = np.unpackbits(data_array)

    # Calculate the data area dimensions (excluding the border)
    data_width = frame_width - 2 * border_size
    data_height = frame_height - 2 * border_size

    # Calculate how many data bits fit per frame (each bit uses pixel_size x pixel_size)
    bits_per_row = data_width // pixel_size
    bits_per_col = data_height // pixel_size
    bits_per_frame = bits_per_row * bits_per_col

    logging.info(f"Creating {bits_per_col}x{bits_per_row} bits "
                 f"per frame (pixel_size={pixel_size})")

    # Calculate the number of frames required
    num_frames = (len(binary_data) + bits_per_frame - 1) // bits_per_frame

    # Pad the binary data to fit exactly into the frames
    padding = num_frames * bits_per_frame - len(binary_data)
    if padding > 0:
        binary_data = np.append(binary_data, np.zeros(padding, dtype=np.uint8))

    # Reshape the binary data into frames (logical grid of bits)
    frames = binary_data.reshape((num_frames, bits_per_col, bits_per_row))

    # Convert binary frames to black and white images with borders
    framed_frames = []
    for frame in frames:
        # Convert 0s to black (0) and 1s to white (255)
        image = frame * 255

        # Scale up each bit to pixel_size x pixel_size block
        if pixel_size > 1:
            image = np.repeat(np.repeat(image, pixel_size, axis=0), pixel_size, axis=1)

        # Pad to fill the data area if dimensions don't divide evenly
        pad_height = data_height - image.shape[0]
        pad_width = data_width - image.shape[1]
        if pad_height > 0 or pad_width > 0:
            image = np.pad(image, ((0, pad_height), (0, pad_width)), constant_values=0)

        # Add a border around the frame
        framed_frame = cv2.copyMakeBorder(
            image, border_size, border_size, border_size, border_size,
            cv2.BORDER_CONSTANT, value=255
        )
        framed_frames.append(framed_frame)

    return framed_frames


def create_start_marker(frame_height, frame_width):
    """Create a checkerboard pattern start marker."""
    checkerboard = np.zeros((frame_height, frame_width), dtype=np.uint8)
    checkerboard[::CHECKERBOARD_PATTERN_SIZE, ::CHECKERBOARD_PATTERN_SIZE] = 255
    return checkerboard


def create_end_marker(frame_height, frame_width):
    """Create a white frame end marker."""
    return np.full((frame_height, frame_width), 255, dtype=np.uint8)


def create_video_frames(framed_frames, frame_height, frame_width):
    """Combine all frames including markers."""
    start_marker = create_start_marker(frame_height, frame_width)
    end_marker = create_end_marker(frame_height, frame_width)
    random_frame = np.random.randint(
        0, 256, (frame_height, frame_width), dtype=np.uint8)

    video_frames = (
            [start_marker] +
            framed_frames +
            [end_marker] * END_MARKER_REPEAT_COUNT +
            [random_frame]
    )
    return video_frames


def write_video_file(video_frames, output_video, frame_width, frame_height, fps):
    """Write frames to a video file.
    
    Uses FFV1 lossless codec for AVI files, or mp4v for MP4 files.
    For reliable pixel_size=1 encoding, use .avi extension for lossless output.
    """
    # Determine codec based on output file extension
    ext = os.path.splitext(output_video)[1].lower()

    if ext == ".avi":
        # FFV1 is a lossless codec - best for data integrity
        fourcc = cv2.VideoWriter_fourcc(*"FFV1")
        logging.info("Using FFV1 lossless codec for AVI output")
    elif ext == ".mkv":
        # FFV1 works well with MKV container - lossless
        fourcc = cv2.VideoWriter_fourcc(*"FFV1")
        logging.info("Using FFV1 lossless codec for MKV output")
    else:
        # mp4v for MP4 files - note: this is lossy and may corrupt data at pixel_size=1
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        logging.info(
            "Using mp4v codec (lossy) - consider using .avi or .mkv for pixel_size=1")

    out = cv2.VideoWriter(output_video, fourcc, fps, (frame_width, frame_height))

    if not out.isOpened():
        # Fallback to mp4v if FFV1 is not available
        logging.warning("Failed to open video writer, falling back to mp4v codec")
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        out = cv2.VideoWriter(output_video, fourcc, fps, (frame_width, frame_height))

    for frame in video_frames:
        # Convert grayscale to BGR for video writing
        out.write(cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR))

    out.release()


def save_debug_frames(video_frames, output_video):
    """Save each frame as an image file in a debug folder."""
    # Get the base name of the output video without extension
    base_name = os.path.splitext(os.path.basename(output_video))[0]
    # Get the directory of the output video
    output_dir = os.path.dirname(output_video) if os.path.dirname(output_video) else "."
    # Create debug folder name
    debug_folder = os.path.join(output_dir, f"{base_name}_debug")

    # Create the debug folder if it doesn't exist
    os.makedirs(debug_folder, exist_ok=True)

    # Save each frame as a PNG file
    for i, frame in enumerate(video_frames):
        frame_filename = os.path.join(debug_folder, f"frame_{i:05d}.png")
        cv2.imwrite(frame_filename, frame)

    logging.info(f"Debug frames saved to {debug_folder} ({len(video_frames)} frames)")


def convert_file_to_binary_video(
        input_file,
        output_video,
        frame_width=DEFAULT_FRAME_WIDTH,
        frame_height=DEFAULT_FRAME_HEIGHT,
        border_size=DEFAULT_BORDER_SIZE,
        pixel_size=DEFAULT_PIXEL_SIZE):
    """Convert a file to a binary video representation."""
    # Extract the filename from the input_file path
    filename = os.path.basename(input_file)

    # Calculate MD5 Hash of file (fix: use input_file instead of filename)
    file_hash = calculate_file_hash(input_file)

    # Read the file in binary mode
    with open(input_file, "rb") as f:
        data = f.read()

    # Convert binary data to a numpy array of uint8 (0-255)
    data_array = np.frombuffer(data, dtype=np.uint8)

    # Get the size of the original file (in bytes)
    file_size = len(data_array)

    # Create the file header
    header = create_file_header(filename, file_size, file_hash)

    # Combine the header and the file data
    data_with_header = np.frombuffer(header + data, dtype=np.uint8)

    logging.info(f"Total data with header: {len(data_with_header)} bytes.")
    logging.info(f"File size: {file_size} bytes.")
    logging.info(f"File hash: {file_hash.hexdigest()}")
    logging.info(f"Pixel size: {pixel_size}x{pixel_size}")

    # Create binary frames from the data
    framed_frames = create_binary_frames(
        data_with_header,
        frame_width,
        frame_height,
        border_size,
        pixel_size,
    )

    # Create video frames with markers
    video_frames = create_video_frames(
        framed_frames,
        frame_height,
        frame_width,
    )

    # Write frames to video file
    write_video_file(
        video_frames,
        output_video,
        frame_width,
        frame_height,
        DEFAULT_FPS,
    )
    logging.info(f"Video saved to {output_video}")

    return video_frames


def main(args):
    """Main entry point for the encoder."""
    logging.basicConfig(level=logging.INFO)
    start = datetime.datetime.now()
    logging.info(f"Started encoding: {start}")
    video_frames = convert_file_to_binary_video(args.input_file, args.output_video)
    if args.debug:
        save_debug_frames(video_frames, args.output_video)
    end = datetime.datetime.now()
    logging.info(f"Encoded in: {end - start}")


if __name__ == "__main__":
    parser = ArgumentParser(description="Encoding file to video")
    parser.add_argument(
        "--input-file", help="Input file to encode", required=True)
    parser.add_argument(
        "--output-video", help="Output video file", required=True)
    parser.add_argument(
        "--debug", action="store_true", help="Save debug frames to a folder")
    main(parser.parse_args())
