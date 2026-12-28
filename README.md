# Data Over HDMI

Encode any file into a video stream that can be transmitted over HDMI and decoded on another computer using an HDMI
capture card.

## How It Works

1. **Encoder** converts a file into a series of video frames where each pixel (or block of pixels) represents a binary
   bit
2. **Video** is played on one computer and transmitted via HDMI
3. **Capture Card** on another computer records the video
4. **Decoder** extracts the original file from the captured video

### Frame Structure

- **Start Marker**: Checkerboard pattern to signal data start
- **Data Frames**: Binary data encoded as black (0) and white (1) pixels with white border
- **End Marker**: Multiple consecutive white frames to signal data end

## Installation

### Using Poetry (Recommended)

```bash
# Install dependencies
poetry install

# Activate virtual environment
poetry shell
```

### Using pip

```bash
# Create virtual environment
python -m venv venv

# Activate (Windows)
.\venv\Scripts\activate

# Activate (Linux/Mac)
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Requirements

- Python 3.12+
- OpenCV (`opencv-python>=4.8.0`)
- NumPy (`numpy>=2.0.0`)
- FFmpeg (for HDMI simulation) - [Download FFmpeg](https://ffmpeg.org/download.html)

## Usage

### Basic Encode/Decode (No HDMI)

```bash
# Encode a file to video
python src/encoder.py --input-file myfile.pdf --output-video output.avi

# Decode video back to file
python src/decoder.py --input-video output.avi
```

### HDMI Simulation (with YUV conversion and compression)

```bash
# Encode and simulate HDMI capture
.\encode_and_convert.bat

# Decode the simulated capture
.\decode_hdmiish.bat
```

## Configuration

### Pixel Size (`DEFAULT_PIXEL_SIZE`)

Controls how many pixels represent each data bit. **Must match in both encoder and decoder!**

| Pixel Size | Bits/Frame (1280x720) | Robustness | Use Case                |
|------------|-----------------------|------------|-------------------------|
| 1          | 882,000               | Low        | Lossless capture only   |
| 2          | 220,500               | Medium     | High-quality capture    |
| 3          | 97,860                | High       | Standard capture        |
| 4          | 55,125                | Very High  | Lossy capture/streaming |

Edit in `src/encoder.py` and `src/decoder.py`:

```python
DEFAULT_PIXEL_SIZE = 2  # Change to 1, 2, 3, or 4
```

### Video Codec Settings

#### For Direct Encode (encoder.py)

- **AVI format**: Uses FFV1 lossless codec (recommended)
- **MP4 format**: Uses mp4v lossy codec (only works with pixel_size ≥ 2)

#### For HDMI Simulation (convert_rgb_to_yuv.bat)

The `-crf` (Constant Rate Factor) controls x264 encoding quality:

| CRF   | Quality        | File Size | Simulates                 |
|-------|----------------|-----------|---------------------------|
| 0     | Lossless       | Largest   | Professional PCIe capture |
| 10-15 | Near-lossless  | Large     | High-end USB3 capture     |
| 18-20 | High quality   | Medium    | Mid-range capture cards   |
| 23-28 | Medium quality | Small     | Budget capture cards      |

```batch
REM In convert_rgb_to_yuv.bat:
-c:v libx264 -crf 0 -preset veryslow     # Lossless (for testing)
-c:v libx264 -crf 15 -preset medium      # Realistic high-quality capture
-c:v libx264 -crf 23 -preset fast        # Budget capture simulation
```

**Recommended combinations:**

| Capture Quality | CRF   | Pixel Size     |
|-----------------|-------|----------------|
| Lossless        | 0     | 1-4 (all work) |
| High quality    | 10-15 | 2+             |
| Medium quality  | 18-23 | 3+             |
| Low quality     | 25+   | 4+             |

## HDMI Capture Details

### What HDMI Does

- **HDMI signal**: Lossless digital transmission
- **Capture cards**: Usually compress video (H.264/H.265)

### Simulation Components

The `convert_rgb_to_yuv.bat` script simulates HDMI capture by:

1. **Color space conversion**: RGB → YUV (BT.709)
2. **Chroma subsampling**: YUV420p (typical for capture cards)
3. **Random padding**: Simulates capture offset/borders
4. **H.264 compression**: Simulates capture card encoding

### Auto-Detection

The decoder automatically:

- Detects the data region within padded frames
- Finds the white border around data
- Adjusts thresholds for YUV color range

## Batch Files

| File                     | Purpose                       |
|--------------------------|-------------------------------|
| `encoder.bat`            | Encode file to AVI            |
| `decoder.bat`            | Decode AVI to file            |
| `encode_and_convert.bat` | Encode + HDMI simulation      |
| `decode_hdmiish.bat`     | Decode simulated HDMI capture |
| `convert_rgb_to_yuv.bat` | FFmpeg HDMI simulation        |

## Troubleshooting

### "Corrupted file size header detected"

- Encoder and decoder pixel_size don't match
- Video quality too low (increase pixel_size or lower CRF)
- End marker not detected (check video has proper ending)

### MD5 Mismatch

- Video compression is corrupting data
- Try: Lower CRF value, higher pixel_size
- For lossless: Use CRF 0 or AVI without HDMI simulation

### Start/End Marker Not Detected

- Video is too compressed
- Frame dimensions don't match expected (1280x720)
- Try increasing `COLOR_TOLERANCE` in decoder.py

### Works with pixel_size=1 but not higher

- The FFmpeg CRF is too high (lossy)
- Change to `-crf 0` for lossless
- Or use higher pixel_size with current CRF

## Data Rates

At 5 FPS with 1280x720 resolution:

| Pixel Size | Bits/Second | Bytes/Second | MB/Minute |
|------------|-------------|--------------|-----------|
| 1          | 4,410,000   | 551,250      | 31.5      |
| 2          | 1,102,500   | 137,812      | 7.9       |
| 3          | 489,300     | 61,162       | 3.5       |
| 4          | 275,625     | 34,453       | 2.0       |
