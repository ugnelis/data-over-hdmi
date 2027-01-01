# Data Over HDMI

Send a file as black and white video. Play it full screen on the sending computer
and recover it from a capture card or a recording on the receiving computer.

Version 2 numbers every frame. You can start recording mid-loop, capture the same
frame many times and fill gaps from later loops. The decoder publishes a file
only after its length and SHA-256 match the sender's metadata.

## Connect the hardware

![Mac HDMI output to Magewell HDMI IN, then USB 3.0 to the Windows PC](docs/images/connection.svg)

<table>
<tr>
<td width="32%" align="center">
<img src="docs/images/magewell-hdmi-gen2.png" alt="Magewell USB Capture HDMI Gen 2 showing the HDMI IN port" width="240">
</td>
<td>

**[Magewell USB Capture HDMI Gen 2](https://www.magewell.com/products/usb-capture-hdmi-gen-2)**

1. Connect the Mac's HDMI output to **HDMI IN** on the Magewell. If the Mac has only USB-C ports, use a USB-C to HDMI adapter.
2. Connect the Magewell's USB cable to a **USB 3.0 port on the Windows PC**.

[Start a transfer](#mac-to-windows-with-usb-capture-hdmi) &middot; [Photo by Magewell](https://www.magewell.com/static/product/capture/usb-capture-hdmi-gen-2/product/USBCaptureHDMIGen2_1.png)

</td>
</tr>
</table>

## Try a local round trip

Use Python 3.12 with a fresh virtual environment. From the project root, run

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install .
hdmi-encode --input-file README.md --output-video demo.mkv
hdmi-decode --input-video demo.mkv
cmp README.md received_README.md
```

On Windows, activate with `.venv\Scripts\activate` in Command Prompt and compare
with `fc /b README.md received_README.md`. Poetry users can run `poetry install`
and prefix the commands with `poetry run`.

For development, `python -m pip install -r requirements.txt` and the original
scripts also work without installing the package.

```sh
python src/encoder.py --input-file README.md --output-video example.avi
python src/decoder.py --input-video example.avi --output-file restored.md
```

Use MKV or AVI for lossless FFV1. The optional MP4 writer uses lossy MPEG-4
video. Always test your settings locally before sending an important file.
The sample PDFs use Git LFS. A checkout without the LFS objects contains short
text pointers, so the examples use the README.

## Mac to Windows with USB Capture HDMI

Mirror the Mac display at 1920x1080 and 60 Hz. Install the project dependencies
on both machines, FFplay on macOS and FFmpeg on Windows. Run each command
from the project directory on that machine. SSH and networking are unnecessary.

1. On Windows, close other apps using the card and run `.\receive.bat`.
   Wait for `Waiting on USB Capture HDMI`. Use `.\receive.bat --timeout 0` to
   disable the five-minute limit, which includes waiting for the sender.
2. On the Mac, run `bash send.sh README.md` or replace README.md with a
   quoted file path. The sender encodes the whole file before playback.
   Leave the flashing video full screen and keep the pointer off it.
3. Windows saves `received_<name>` in the current directory after SHA-256
   verification. Existing files are protected. Use `--output-file restored.bin`
   to choose a new destination. Press **q** in FFplay after verification to
   stop playback and remove the temporary video.

### Choosing a speed

The Windows receiver detects the block size. Change speeds on the Mac only.
Restart the receiver if switching modes during a transfer.

| Mac command | Block | Video FPS | Measured time for 1.2 MB |
|---|---|---:|---:|
| `bash send.sh file.zip` (default fast mode) | 2x2 | 30 | 1.25 s |
| `bash send.sh file.zip steady` | 2x2 | 15 | 1.92 s |
| `bash send.sh file.zip safe` | 4x4 | 10 | 9.50 s |

These tests used the same 1,200,000 random bytes and 1080p30 Magewell capture.
Times include Windows receiver startup through verification with playback
already running. Fast and steady show the median of three runs each. Safe
shows one baseline run. All files matched the Mac SHA-256.

The receiver defaults to 59.94 FPS capture (`--capture-fps 60`) so it can
sample each 30 FPS video frame twice. With a 12 MB file in fast mode, three
receives took 8.02, 15.49 and 8.05 seconds. Encoding on the Mac took another
5.38 seconds before playback. Missing frames can require another loop.

- If the card cannot open at 59.94 FPS, run `.\receive.bat --capture-fps 30`.
- If transfers frequently need extra loops, try `steady`. If no transfer
  is detected, confirm the full white border is visible and try `safe`.

## Send over HDMI

1. Connect the sender's HDMI output to the receiver's capture card. Start with
   a 1280×720 signal and keep the full white border visible. Disable overscan,
   overlays and motion smoothing. Keep the pointer off the video.
2. On the sender, create a video and loop it on the HDMI display. The shell
   helper requires FFplay and plays continuously until you press **q**.

   ```sh
   hdmi-encode --input-file archive.zip --output-video transfer.mkv
   ./play_output.sh transfer.mkv
   ```

   On Windows or without Bash, use
   `ffplay -fs -loop 0 -noframedrop -an -sn -i transfer.mkv`.
3. On the receiver, choose the OpenCV device index for your capture card.
   For a 720p transfer with a five-minute capture budget, run

   ```sh
   hdmi-decode --device 0 --timeout 300 --output-file restored.zip
   ```

   The decoder stops at the first complete, verified transfer. Allow time for
   several loops. The timeout is checked between device reads. A blocked driver
   can delay it. For a recording, use `hdmi-decode --input-video capture.mkv`.
4. Check the exit code and the verification message. A nonzero exit means the
   transfer failed. The receiver discards its temporary files on normal failure
   or interruption. Keep one decoding session open across loops.

Video exposes both the filename and the content. The checks detect accidental
corruption. They provide no authentication or encryption. Only open recovered
files from a trusted source.

## Options and trade-offs

| Option | Default | Effect |
|---|---|---|
| `--resolution` | Encode 720p, decode auto | 720p or 1080p. For live 1080p use `--resolution 1080p` on both ends to request the matching device mode. |
| `--pixel-size` | Encode 2, decode auto | 1–4 pixels per side of a bit. Larger blocks tolerate more scaling and compression. |
| `--fps` | 10 | Encoder playback rate. Lower it if many frames are lost. |
| `--parity` | 8 | One extra recovery frame per group of 1–64 data frames. Set 0 to disable group parity. |
| `--debug` | Off | Encoder also writes PNGs to a new `<stem>_debug` directory. They contain file data. |
| `--output-file` | `received_<name>` | Receiver destination. An overlong prefixed name falls back to `received_file`. |
| `--overwrite` | Off | Explicitly replace an existing destination after success. Both CLIs support this. |
| `--threshold` | Automatic | Receiver override from 0 to 254. Try 128 if brightness detection fails. |
| `--max-bytes` | 16 GiB | Receiver limit on declared file size, expressed in bytes. |
| `--timeout` | 0 | Maximum capture duration in seconds. Zero waits until completion or end of input. |
| `--no-legacy` | Off | Only look for version 2 frames. |

At 720p and 10 FPS, the following estimates include headers, error correction
and one parity frame per eight data frames. Short final groups, playback gaps
and extra loops reduce the effective rate.

| Pixel size | Payload bytes per data frame | MiB per minute |
|---|---:|---:|
| 1 | 106,475 | 54.16 |
| 2 | 26,379 | 13.42 |
| 3 | 11,537 | 5.87 |
| 4 | 6,355 | 3.23 |

The encoder reads the source twice, once for its digest and once to emit
frames. The receiver writes directly to a temporary file by frame index. RAM
holds a few working frames and index bookkeeping. Allow disk space for the
destination and pending parity data. The default no-overwrite mode uses a
hard link to publish atomically and requires a filesystem that supports it.

## How recovery works

- The decoder locates the white border, resizes the region and averages each
  pixel block. Otsu thresholding operates on those same integer averages.
- Every frame carries its own metadata and CRC. A burst of bad pixels can be
  corrected within a frame. Frames that still fail CRC are skipped.
- One XOR recovery frame repairs one missing data frame in its group. If two
  are missing, another loop can supply either one. Duplicate frames and frames
  from other transfers are ignored after the receiver selects a transfer.
- The receiver checks the complete file even when all frame checks passed.

For the byte layout and error correction algorithm, see
[the protocol specification](PROTOCOL.md).

### Older videos

The decoder also reads complete original-format videos with their dotted
start marker and MD5 checksum. Specify `--pixel-size` for legacy videos made
with a value other than 2. Legacy frames have no sequence numbers. Use the
original frame rate and a single uninterrupted pass. Older decoders cannot
read version 2 videos.

### Troubleshooting

| Symptom | What to check |
|---|---|
| No valid transfer | Confirm the capture source and full border. Try native resolution and larger pixel blocks. |
| Missing frames | Record additional loops in the same capture. Lower FPS or reduce the parity group size. |
| Hash mismatch | Keep the original file. Repeat the transfer with lossless video and check for cropping or overlays. |
| Output already exists | Choose another name or intentionally pass `--overwrite`. |
| Video writer unavailable | Check that your OpenCV build includes FFV1 support. The encoder never silently substitutes a lossy codec. |

## Development and capture simulation

Run the test suite from the repository root. FFmpeg with libx264 enables
the optional capture simulations. Tests use temporary directories and
synthetic payloads. The device test uses a mock capture card.

```sh
python -m unittest discover -s tests -v
python -m pip install "ruff==0.17.8" "coverage>=7.18.1,<8"
ruff check src tests
ruff format --check src tests
coverage run -m unittest discover -s tests
coverage combine
coverage report -m
```

The Windows helpers use the local Python scripts. Run
`encode_and_convert.bat myfile.bin` from the project root to write
`output.avi`, add random padding and YUV420p H.264 compression with FFmpeg,
then play `output_hdmiish.avi` in VLC. Run `decode_hdmiish.bat` to recover it.
The encoder helpers default to README.md and refuse to replace existing
videos. The tests also cover 60 FPS duplication, dropped frames, rescaling,
black lead-in frames and H.264 at CRF 0, 15 and 23.
