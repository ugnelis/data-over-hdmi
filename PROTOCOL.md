# DHD2 video format

Every video frame is independently decodable. There are no separate start or
end markers. A transfer is identified by its grid, filename, length, SHA-256
digest and parity group size. The first valid packet selects the transfer.

## Grid

Use 1280×720 or 1920×1080 with a 10-pixel white border. Inside the border,
divide the image into square cells of side 1, 2, 3 or 4 pixels. Start at the
top left, move right, then down. Black is 0 and white is 1. Incomplete rows
and columns of pixels and unused trailing bits are black. Bytes use the most
significant bit first.

For a grid of R complete rows and C complete columns, let B = floor(R × C / 8)
and S = ceil(B / 255). Each frame contains a 307-byte header, B − 311 − 8S
payload bytes, a four-byte CRC and 8S error correction bytes.

## Packet layout

Multibyte integers are unsigned and little-endian.

| Offset | Bytes | Meaning |
|---:|---:|---|
| 0 | 4 | ASCII `DHD2` |
| 4 | 1 | 0 for data, 1 for group parity |
| 5 | 1 | Pixel size |
| 6 | 1 | Group size, 0 to disable or 1–64 |
| 7 | 1 | UTF-8 filename length, 1–255 |
| 8 | 4 | Zero-based data index or first data index of a parity group |
| 12 | 8 | File length in bytes |
| 20 | 32 | Raw SHA-256 of the entire original file |
| 52 | 255 | UTF-8 basename padded on the right with zero bytes |
| 307 | P | Payload of capacity P = B − 311 − 8S |
| 307 + P | 4 | CRC-32 as returned by zlib over the header and padded payload |
| 311 + P | 8S | Interleaved Hamming check bytes |

Data count is max(1, ceil(file length / P)), limited to 2³² frames. The last
payload is zero-padded. Empty files have one empty, padded data payload.
Parity is the bytewise XOR of padded payloads in consecutive groups, starting
at index zero. Each group's parity follows its data, including the final short
group. Arrival order does not affect reconstruction.

## Error correction

Treat the header, payload and CRC as one byte string. Append virtual zeros to
a length of 247 × S and reshape it row by row to 247 rows and S columns.
Each column is a stripe. Each bit plane in a stripe uses a Hamming(255, 247)
code. Assign the data rows the ascending labels from 1 to 255 that are not
powers of two. For k from 0 to 7, XOR all rows whose label has bit k set.
Append these eight check rows in that order. Omit the virtual padding.

Check the packet CRC first. On failure, recompute the check rows and XOR them
with the received checks. For each stripe and bit plane, interpret the eight
result bits as a row label, least significant bit first. Flip the indicated
data bit if the label identifies a transmitted data row. Ignore zero labels,
check-bit labels and virtual padding. Accept only if the resulting header and
CRC pass validation. Multiple errors in one codeword can exceed this code's
capacity.

If a group has one missing payload, XOR the parity with all other group
payloads to reconstruct it. Trim the final payload to the declared file size
and verify the complete SHA-256 before publishing.
