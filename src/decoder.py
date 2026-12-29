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
DEFAULT_PIXEL_SIZE = 2  # Each data bit is represented by a PIXEL_SIZE x PIXEL_SIZE block # noqa: E501
CHECKERBOARD_PATTERN_SIZE = 10
START_MARKER_TOLERANCE = 10
END_MARKER_COLOR = 235  # YUV/x264 compression often clamps white to ~235
COLOR_TOLERANCE = 60  # More tolerance for compression artifacts
END_MARKER_CONSECUTIVE_COUNT = 2  # Require multiple white frames to confirm end marker
FILE_SIZE_HEADER_LENGTH = 4
MD5_HASH_LENGTH = 16
CORRUPTED_FILE_SIZE_MARKER = 4294967295  # 0xFFFFFFFF
DATA_CORRELATION_THRESHOLD = 5
FRAME_SIMILARITY_THRESHOLD = 0.1
# Auto-detection settings
WHITE_BORDER_THRESHOLD = 180  # Threshold for detecting white border (lower for YUV compression) # noqa: E501
MIN_BORDER_WIDTH = 5  # Minimum border width to detect
AUTO_DETECT_ENABLED = True  # Enable auto-detection of data region


def create_checkerboard_pattern(frame_height, frame_width):
    """Create a checkerboard pattern for the start marker."""
    checkerboard = np.zeros((frame_height, frame_width), dtype=np.uint8)
    checkerboard[::CHECKERBOARD_PATTERN_SIZE, ::CHECKERBOARD_PATTERN_SIZE] = 255
    return checkerboard


def detect_data_region(frame, white_threshold=WHITE_BORDER_THRESHOLD):
    """Detect the data region by finding the white border.
    
    The encoder adds a white border around data frames. This function
    finds that border to extract the original frame from a padded/shifted capture.
    
    Uses edge detection to find the rectangular boundary where the white border
    meets the black padding.
    
    Returns:
        tuple: (x, y, width, height) of the detected region, or None if not found
    """
    h, w = frame.shape

    # Method 1: Find transitions from dark to bright (the white border edge)
    # Scan from each edge to find where brightness jumps

    # Find left edge (scan from left)
    left = 0
    for x in range(w // 4):  # Only scan first quarter
        col_mean = np.mean(frame[:, x])
        if col_mean > white_threshold:
            left = x
            break

    # Find right edge (scan from right)
    right = w
    for x in range(w - 1, w * 3 // 4, -1):  # Only scan last quarter
        col_mean = np.mean(frame[:, x])
        if col_mean > white_threshold:
            right = x + 1
            break

    # Find top edge (scan from top)
    top = 0
    for y in range(h // 4):  # Only scan first quarter
        row_mean = np.mean(frame[y, :])
        if row_mean > white_threshold:
            top = y
            break

    # Find bottom edge (scan from bottom)
    bottom = h
    for y in range(h - 1, h * 3 // 4, -1):  # Only scan last quarter
        row_mean = np.mean(frame[y, :])
        if row_mean > white_threshold:
            bottom = y + 1
            break

    # Validate the detected region
    detected_w = right - left
    detected_h = bottom - top

    # Check if we found a reasonable region (at least 100x100 and not the whole frame)
    if detected_w > 100 and detected_h > 100 and \
            (detected_w < w - 10 or detected_h < h - 10):
        logging.debug(
            f"Detected region: "
            f"left={left}, "
            f"top={top}, "
            f"w={detected_w}, "
            f"h={detected_h}"
        )
        return (left, top, detected_w, detected_h)

    # Method 2: Fallback - use contour detection
    _, binary = cv2.threshold(frame, white_threshold, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    if contours:
        # Find the largest contour
        largest = max(contours, key=cv2.contourArea)
        x, y, cw, ch = cv2.boundingRect(largest)
        if cw > 100 and ch > 100:
            return (x, y, cw, ch)

    return None


def extract_frame_region(frame, region):
    """Extract the frame region and resize to expected dimensions."""
    if region is None:
        return frame

    x, y, w, h = region
    return frame[y:y + h, x:x + w]


def detect_original_dimensions(frame, region):
    """Detect the original frame dimensions from the extracted region."""
    if region is None:
        return frame.shape[1], frame.shape[0]  # width, height

    _, _, w, h = region
    return w, h


def detect_start_marker(frame, checkerboard_pattern):
    """Detect the start marker by comparing the frame to the checkerboard pattern."""
    diff = np.mean(np.abs(frame - checkerboard_pattern))
    return diff < START_MARKER_TOLERANCE


def detect_end_marker(frame, tolerance=COLOR_TOLERANCE):
    """Detect the end marker (white frame).
    
    The end marker is a completely white frame (all 255 pixels).
    We check both the average color AND low variance to distinguish
    from data frames that happen to have many white pixels.
    
    After YUV/x264 compression, white may be clamped to ~235 and have some noise.
    """
    average_color = np.mean(frame)
    # End marker should be nearly all white with low variance
    # Data frames with many 1s will still have significant variance
    variance = np.var(frame)

    is_bright_enough = np.abs(average_color - END_MARKER_COLOR) < tolerance
    # Allow more variance for compressed video (noise from compression)
    # x264 compression can introduce variance up to ~600 on white frames
    is_uniform = variance < 1000

    return is_bright_enough and is_uniform


def process_data_frame(
        cropped_frame,
        previous_data_frame,
        threshold,
        handled,
        use_adaptive=True):
    """Process a data frame and determine if it should be added to binary data."""
    if previous_data_frame is None:
        return None, cropped_frame, False

    # Use absolute difference to detect frame changes
    # Convert to float to avoid uint8 underflow when subtracting
    # (e.g., 50 - 200 as uint8 = 106, not -150)
    abs_diff = np.mean(np.abs(
        cropped_frame.astype(np.float32) - previous_data_frame.astype(np.float32)
    ))

    def binarize_frame(frame, log_threshold=False):
        """Convert frame to binary using appropriate threshold."""
        if use_adaptive:
            # Use adaptive threshold for YUV-compressed video
            adaptive_thresh = calculate_adaptive_threshold(frame)
            if log_threshold:
                logging.debug(
                    f"Adaptive threshold: {adaptive_thresh}, "
                    f"frame min={np.min(frame):.1f}, "
                    f"max={np.max(frame):.1f}")
            return (frame > adaptive_thresh).astype(np.uint8)
        else:
            return (frame > threshold).astype(np.uint8)

    if abs_diff > DATA_CORRELATION_THRESHOLD:
        # Frames are different - output the previous frame
        if not handled:
            binary_frame = binarize_frame(previous_data_frame)
            return binary_frame.flatten(), cropped_frame, False
        return None, cropped_frame, False
    elif abs_diff < FRAME_SIMILARITY_THRESHOLD and not handled:
        # Frames are nearly identical (duplicate from video codec)
        binary_frame = binarize_frame(cropped_frame)
        return binary_frame.flatten(), cropped_frame, True

    # abs_diff is between thresholds - this shouldn't normally happen
    # but if it does, treat as a new frame to avoid losing data
    logging.debug(f"Ambiguous frame difference: {abs_diff:.2f}")
    if not handled:
        binary_frame = binarize_frame(previous_data_frame)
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


def calculate_adaptive_threshold(frame, log_stats=False):
    """Calculate an adaptive threshold based on the frame's pixel distribution.
    
    For YUV-compressed video, pixel values may not be 0/255 but something
    like 16/235 (TV range). This function finds a threshold between the
    two main clusters of pixel values.
    """
    # Ensure values are in valid uint8 range (important
    # for float arrays from downsampling)
    frame_clipped = np.clip(frame, 0, 255)
    frame_uint8 = frame_clipped.astype(np.uint8)
    threshold_value, _ = cv2.threshold(
        frame_uint8,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    if log_stats:
        min_val, max_val = np.min(frame), np.max(frame)
        mean_val = np.mean(frame)
        logging.info(
            f"Frame stats: "
            f"min={min_val:.1f}, "
            f"max={max_val:.1f}, "
            f"mean={mean_val:.1f}, "
            f"otsu_thresh={threshold_value}"
        )

    return threshold_value


def detect_start_marker_auto(frame, tolerance=START_MARKER_TOLERANCE):
    """Detect start marker using checkerboard pattern detection.
    
    Works with auto-detected frame regions by looking for the characteristic
    checkerboard pattern regardless of exact dimensions.
    """
    # Check if frame has the checkerboard pattern characteristics
    # The pattern has pixels at regular intervals
    h, w = frame.shape

    # Sample at the expected checkerboard spacing
    spacing = CHECKERBOARD_PATTERN_SIZE

    # Check corners and edges for the pattern
    sample_points = []
    for y in range(0, min(h, 100), spacing):
        for x in range(0, min(w, 100), spacing):
            sample_points.append(frame[y, x])

    if not sample_points:
        return False

    # In a checkerboard, sampled points at spacing intervals should be bright
    avg_sample = np.mean(sample_points)

    # Also check that the frame has high variance (not uniform)
    frame_var = np.var(frame[:100, :100]) if h > 100 and w > 100 else np.var(frame)

    # Checkerboard has specific pattern - high variance and bright sample points
    return avg_sample > 200 and frame_var > 5000


def extract_frames_from_video(
        input_video,
        frame_width,
        frame_height,
        border_size,
        threshold,
        pixel_size):
    """Extract binary data frames from the video.
    
    Supports auto-detection of data region for HDMI-captured videos
    that may have padding or offset.
    """
    cap = cv2.VideoCapture(input_video)
    if not cap.isOpened():
        raise Exception("Could not open video file")

    # Calculate expected data area dimensions
    data_width = frame_width - 2 * border_size
    data_height = frame_height - 2 * border_size

    # Log the expected dimensions
    bits_per_row = data_width // pixel_size
    bits_per_col = data_height // pixel_size
    logging.info(
        f"Expecting {bits_per_col}x{bits_per_row} "
        f"bits per frame (pixel_size={pixel_size})"
    )

    binary_data = []
    in_file_data = False
    previous_data_frame = None
    handled = False
    consecutive_white_frames = 0
    pending_white_frames = []
    frame_count = 0
    detected_region = None
    region_detection_done = False

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1

        # Convert frame to grayscale
        gray_frame_original = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray_frame = gray_frame_original.copy()

        # Before start marker is found, try to detect it in the full frame
        if not in_file_data:
            # Try with the original frame first (in case there's padding)
            # Attempt auto-detection to find the data region
            if AUTO_DETECT_ENABLED and detected_region is None:
                detected_region = detect_data_region(gray_frame)
                if detected_region is not None:
                    x, y, w, h = detected_region
                    logging.info(
                        f"Auto-detected data region: x={x}, y={y}, w={w}, h={h}")

            # Extract and resize for start marker detection
            if detected_region is not None:
                x, y, w, h = detected_region
                gray_frame = gray_frame[y:y + h, x:x + w]

            gray_frame = cv2.resize(gray_frame, (frame_width, frame_height))
            checkerboard_pattern = \
                create_checkerboard_pattern(frame_height, frame_width)

            if detect_start_marker(gray_frame, checkerboard_pattern) or \
                    detect_start_marker_auto(gray_frame):
                logging.info(f"Start marker detected at frame {frame_count}!")
                in_file_data = True
                consecutive_white_frames = 0
                pending_white_frames = []
                # Reset region detection to re-detect on first DATA frame
                # The start marker (checkerboard) has different characteristics
                detected_region = None
                region_detection_done = False
            continue

        # After start marker, auto-detect region on the FIRST data frame
        # Data frames have a white border which is better for detection
        if AUTO_DETECT_ENABLED and not region_detection_done:
            detected_region = detect_data_region(gray_frame_original)
            if detected_region is not None:
                x, y, w, h = detected_region
                logging.info(
                    f"Auto-detected data region from data frame: "
                    f"x={x}, y={y}, w={w}, h={h}"
                )
            region_detection_done = True
            # Log pixel statistics of first data frame for debugging
            logging.info(
                f"First data frame pixel stats: "
                f"min={np.min(gray_frame_original)}, "
                f"max={np.max(gray_frame_original)}, "
                f"mean={np.mean(gray_frame_original):.1f}"
            )

        # Extract the data region if detected (no margin to avoid misalignment)
        if detected_region is not None:
            x, y, w, h = detected_region
            gray_frame = gray_frame_original[y:y + h, x:x + w]
        else:
            gray_frame = gray_frame_original

        # Resize to expected dimensions
        gray_frame = cv2.resize(gray_frame, (frame_width, frame_height))

        # Detect end marker - require multiple consecutive white frames
        is_end_marker = detect_end_marker(gray_frame)
        avg = np.mean(gray_frame)
        var = np.var(gray_frame)
        # Log first few frames, every 20th frame, and frames that might be end markers
        if frame_count <= 5 or frame_count % 20 == 0 or avg > 180 or is_end_marker:
            logging.debug(
                f"Frame {frame_count}: avg={avg:.1f}, "
                f"var={var:.1f}, is_end={is_end_marker}"
            )

        if in_file_data and is_end_marker:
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
                    adaptive_thresh = calculate_adaptive_threshold(previous_data_frame)
                    binary_frame = \
                        (previous_data_frame > adaptive_thresh).astype(np.uint8)
                    binary_data.append(binary_frame.flatten())
                break
            continue

        # If we had pending white frames but this frame is not white,
        # those were actually data frames - process them now
        if consecutive_white_frames > 0:
            logging.debug(
                f"False end marker - processing {len(pending_white_frames)} "
                f"pending frames as data"
            )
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

    if not binary_data:
        logging.warning(
            f"No data frames extracted! Processed {frame_count} frames total.")
    else:
        logging.info(
            f"Extracted {len(binary_data)} data frames from {frame_count} total frames")
        if consecutive_white_frames < END_MARKER_CONSECUTIVE_COUNT:
            logging.warning(
                f"End marker NOT detected! Video ended without proper end marker. "
                f"Last consecutive_white_frames={consecutive_white_frames}")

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
    logging.basicConfig(level=logging.DEBUG)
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
