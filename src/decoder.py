import logging
from argparse import ArgumentParser
import numpy as np
import cv2
import datetime
import hashlib

# Constants
DEFAULT_FRAME_WIDTH = 1280
DEFAULT_FRAME_HEIGHT = 720
DEFAULT_BORDER_SIZE = 10
DEFAULT_THRESHOLD = 128
DEFAULT_PIXEL_SIZE = 2  # Each data bit is represented by a PIXEL_SIZE x PIXEL_SIZE block
CHECKERBOARD_PATTERN_SIZE = 10
START_MARKER_TOLERANCE = 10
END_MARKER_COLOR = 255
COLOR_TOLERANCE = 50
END_MARKER_CONSECUTIVE_COUNT = 2  # Require multiple white frames to confirm end marker
FILE_SIZE_HEADER_LENGTH = 4
MD5_HASH_LENGTH = 16
CORRUPTED_FILE_SIZE_MARKER = 4294967295  # 0xFFFFFFFF
DATA_CORRELATION_THRESHOLD = 5
FRAME_SIMILARITY_THRESHOLD = 0.1


def create_checkerboard_pattern(frame_height, frame_width):
    """Create a checkerboard pattern for the start marker."""
    checkerboard = np.zeros((frame_height, frame_width), dtype=np.uint8)
    checkerboard[::CHECKERBOARD_PATTERN_SIZE, ::CHECKERBOARD_PATTERN_SIZE] = 255
    return checkerboard


def detect_start_marker(frame, checkerboard_pattern):
    """Detect the start marker by comparing the frame to the checkerboard pattern."""
    diff = np.mean(np.abs(frame - checkerboard_pattern))
    return diff < START_MARKER_TOLERANCE


def detect_end_marker(frame, tolerance=COLOR_TOLERANCE):
    """Detect the end marker (white frame).
    
    The end marker is a completely white frame (all 255 pixels).
    We check both the average color AND low variance to distinguish
    from data frames that happen to have many white pixels.
    """
    average_color = np.mean(frame)
    # End marker should be nearly all white with very low variance
    # Data frames with many 1s will still have significant variance
    variance = np.var(frame)
    
    is_bright_enough = np.abs(average_color - END_MARKER_COLOR) < tolerance
    is_uniform = variance < 100  # Uniform white frame has variance near 0
    
    return is_bright_enough and is_uniform


def process_data_frame(cropped_frame, previous_data_frame, threshold, handled):
    """Process a data frame and determine if it should be added to binary data."""
    if previous_data_frame is None:
        return None, cropped_frame, False

    # Use absolute difference to detect frame changes
    # Convert to float to avoid uint8 underflow when subtracting
    # (e.g., 50 - 200 as uint8 = 106, not -150)
    abs_diff = np.mean(np.abs(
        cropped_frame.astype(np.float32) - previous_data_frame.astype(np.float32)
    ))

    if abs_diff > DATA_CORRELATION_THRESHOLD:
        # Frames are different - output the previous frame
        if not handled:
            binary_frame = (previous_data_frame > threshold).astype(np.uint8)
            return binary_frame.flatten(), cropped_frame, False
        return None, cropped_frame, False
    elif abs_diff < FRAME_SIMILARITY_THRESHOLD and not handled:
        # Frames are nearly identical (duplicate from video codec)
        binary_frame = (cropped_frame > threshold).astype(np.uint8)
        return binary_frame.flatten(), cropped_frame, True

    # abs_diff is between thresholds - this shouldn't normally happen
    # but if it does, treat as a new frame to avoid losing data
    logging.debug(f"Ambiguous frame difference: {abs_diff:.2f}")
    if not handled:
        binary_frame = (previous_data_frame > threshold).astype(np.uint8)
        return binary_frame.flatten(), cropped_frame, False
    return None, cropped_frame, False


def downsample_frame(frame, pixel_size, data_width, data_height):
    """Downsample frame by averaging pixel_size x pixel_size blocks.
    
    Uses the same calculation as the encoder to ensure consistent dimensions.
    """
    if pixel_size == 1:
        return frame

    # Use the same calculation as encoder for consistency
    bits_per_row = data_width // pixel_size
    bits_per_col = data_height // pixel_size

    # Calculate the actual pixel dimensions used by the encoder
    used_width = bits_per_row * pixel_size
    used_height = bits_per_col * pixel_size

    # Crop to the exact dimensions used by the encoder (excludes padding)
    cropped = frame[:used_height, :used_width]

    # Reshape and average the blocks
    reshaped = cropped.reshape(bits_per_col, pixel_size, bits_per_row, pixel_size)
    downsampled = reshaped.mean(axis=(1, 3))

    return downsampled


def extract_frames_from_video(
        input_video,
        frame_width,
        frame_height,
        border_size,
        threshold,
        pixel_size):
    """Extract binary data frames from the video."""
    cap = cv2.VideoCapture(input_video)
    if not cap.isOpened():
        raise Exception("Could not open video file")

    checkerboard_pattern = create_checkerboard_pattern(frame_height, frame_width)

    # Calculate data area dimensions (same as encoder)
    data_width = frame_width - 2 * border_size
    data_height = frame_height - 2 * border_size

    # Log the expected dimensions
    bits_per_row = data_width // pixel_size
    bits_per_col = data_height // pixel_size
    logging.info(f"Expecting {bits_per_col}x{bits_per_row} bits per frame (pixel_size={pixel_size})")

    binary_data = []
    in_file_data = False
    previous_data_frame = None
    handled = False
    consecutive_white_frames = 0
    pending_white_frames = []  # Store frames that might be end markers or data
    frame_count = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1

        # Convert frame to grayscale
        gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray_frame = cv2.resize(gray_frame, (frame_width, frame_height))

        # Detect start marker
        if detect_start_marker(gray_frame, checkerboard_pattern):
            logging.info("Start marker detected!")
            in_file_data = True
            consecutive_white_frames = 0
            pending_white_frames = []
            continue

        # Detect end marker - require multiple consecutive white frames
        if in_file_data and detect_end_marker(gray_frame):
            consecutive_white_frames += 1
            # Store this frame in case it's actually data
            cropped = gray_frame[
                border_size:frame_height - border_size,
                border_size:frame_width - border_size
            ]
            downsampled = downsample_frame(cropped, pixel_size, data_width, data_height)
            pending_white_frames.append(downsampled)
            
            if consecutive_white_frames >= END_MARKER_CONSECUTIVE_COUNT:
                logging.info(f"End marker detected after {frame_count} frames!")
                # Output the last unhandled data frame before end marker
                if not handled and previous_data_frame is not None:
                    binary_frame = (previous_data_frame > threshold).astype(np.uint8)
                    binary_data.append(binary_frame.flatten())
                break
            continue
        
        # If we had pending white frames but this frame is not white,
        # those were actually data frames - process them now
        if consecutive_white_frames > 0:
            logging.debug(f"False end marker - processing {len(pending_white_frames)} pending frames as data")
            for pending_frame in pending_white_frames:
                binary_frame_data, previous_data_frame, handled = process_data_frame(
                    pending_frame, previous_data_frame, threshold, handled
                )
                if binary_frame_data is not None:
                    binary_data.append(binary_frame_data)
            consecutive_white_frames = 0
            pending_white_frames = []

        # Process file data frames
        if in_file_data:
            cropped_frame = gray_frame[
                            border_size:frame_height - border_size,
                            border_size:frame_width - border_size
                            ]

            # Downsample the frame based on pixel_size
            downsampled_frame = downsample_frame(
                cropped_frame, pixel_size, data_width, data_height
            )

            binary_frame_data, previous_data_frame, handled = process_data_frame(
                downsampled_frame, previous_data_frame, threshold, handled
            )

            if binary_frame_data is not None:
                binary_data.append(binary_frame_data)
        else:
            previous_data_frame = None

    cap.release()

    logging.info(f"Extracted {len(binary_data)} data frames")

    if not binary_data:
        raise Exception("No file data found in the video")

    return binary_data


def parse_file_header(byte_array):
    """Parse the file header and extract metadata."""
    cursor = 0

    # Extract file size
    file_size = int.from_bytes(
        byte_array[cursor:cursor + FILE_SIZE_HEADER_LENGTH],
        byteorder="little"
    )
    logging.info(f"Original file size: {file_size} bytes")

    if file_size == CORRUPTED_FILE_SIZE_MARKER:
        raise Exception("Corrupted file size header detected!")

    cursor += FILE_SIZE_HEADER_LENGTH

    # Extract filename length and filename
    filename_length = int(byte_array[cursor])
    cursor += 1

    try:
        filename = byte_array[cursor:cursor + filename_length].tobytes().decode("utf-8")
    except Exception:
        raise Exception("Corrupted file name header detected!")

    cursor += filename_length

    # Extract MD5 hash
    try:
        file_md5_hash = byte_array[cursor:cursor + MD5_HASH_LENGTH].tobytes().hex()
    except Exception:
        raise Exception("Corrupted file hash header detected!")

    cursor += MD5_HASH_LENGTH

    return file_size, filename, file_md5_hash, cursor


def verify_and_save_file(file_data, file_md5_hash, filename, output_file):
    """Verify file integrity and save to disk."""
    calculated_md5 = hashlib.md5(file_data).hexdigest()

    if calculated_md5 == file_md5_hash:
        logging.info(
            f"Success!! Received and calculated MD5 hashes match: {calculated_md5}")
    else:
        logging.warning("Error!! MD5 mismatch with the received hash.")
        logging.warning(f"Received MD5: {file_md5_hash}")
        logging.warning(f"Calculated MD5: {calculated_md5}")

    if output_file is None:
        output_file = f"received_{filename}"

    with open(output_file, "wb") as f:
        f.write(file_data)

    logging.info(f"File saved to {output_file}")


def convert_binary_video_to_file(
        input_video,
        output_file,
        border_size=DEFAULT_BORDER_SIZE,
        threshold=DEFAULT_THRESHOLD,
        frame_width=DEFAULT_FRAME_WIDTH,
        frame_height=DEFAULT_FRAME_HEIGHT,
        pixel_size=DEFAULT_PIXEL_SIZE):
    """Convert a binary video back to the original file."""
    # Extract binary data frames from video
    binary_data = extract_frames_from_video(
        input_video, frame_width, frame_height, border_size, threshold, pixel_size
    )

    # Combine all binary data into a single array
    binary_array = np.concatenate(binary_data)

    # Convert binary data back to bytes
    byte_array = np.packbits(binary_array)

    # Parse file header
    file_size, filename, file_md5_hash, cursor = parse_file_header(byte_array)

    # Extract the file data
    logging.info(f"Extracting data from {cursor} to {cursor + file_size}")
    file_data = byte_array[cursor:cursor + file_size]

    # Verify and save file
    verify_and_save_file(file_data, file_md5_hash, filename, output_file)


def main(args):
    """Main entry point for the decoder."""
    logging.basicConfig(level=logging.INFO)
    start = datetime.datetime.now()
    logging.info(f"Started decoding: {start}")
    convert_binary_video_to_file(args.input_video, None)
    end = datetime.datetime.now()
    logging.info(f"Decoded in: {end - start}")


if __name__ == "__main__":
    parser = ArgumentParser(description="Decoding video to file")
    parser.add_argument(
        "--input-video", help="Input video file to decode", required=True)
    main(parser.parse_args())
