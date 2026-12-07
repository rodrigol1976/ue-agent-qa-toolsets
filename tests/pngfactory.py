"""Test helper (not a test): builds PNG files with the standard library only.

The factory applies the requested PNG filter (0 None, 1 Sub, 2 Up, 3 Average,
4 Paeth) to every scanline for real, so a decoder that mishandles a filter
cannot pass by accident. It can also forge the IHDR (sides, bit depth, colour
type, interlace) and corrupt one CRC, which is how the refusals are built
without allocating a large image: the IHDR may claim 8193x8192 while the IDAT
holds one pixel.

Nothing here imports `ue_agent_qa`: the factory is an independent oracle.
"""
import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"

# samples per pixel for each PNG colour type
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}

PALETTE = b"".join(bytes((i, 255 - i, (i * 3) & 0xFF)) for i in range(256))


def default_pixels(width, height, channels, sample_bytes=1):
    """Deterministic pixels that vary with x, y and channel (and not linearly,
    so Sub, Up, Average and Paeth all produce bytes different from None)."""
    out = bytearray()
    for y in range(height):
        for x in range(width):
            for c in range(channels * sample_bytes):
                out.append(((x * 37 + y * 11 + c * 53) ^ (x * y)) & 0xFF)
    return bytes(out)


def rgb_to_rgba(rgb):
    """Reference expansion of RGB samples: alpha 255 after every pixel."""
    out = bytearray()
    for i in range(0, len(rgb), 3):
        out += rgb[i:i + 3]
        out.append(255)
    return bytes(out)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def filter_row(filter_type, row, prev, bpp):
    """PNG spec filter of one scanline: `row` and `prev` are UNFILTERED bytes."""
    out = bytearray(len(row))
    for i, x in enumerate(row):
        a = row[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        if filter_type == 0:
            pred = 0
        elif filter_type == 1:
            pred = a
        elif filter_type == 2:
            pred = b
        elif filter_type == 3:
            pred = (a + b) // 2
        elif filter_type == 4:
            pred = _paeth(a, b, c)
        else:
            raise ValueError("no such PNG filter: %r" % (filter_type,))
        out[i] = (x - pred) & 0xFF
    return bytes(out)


def _chunk(chunk_type, data, bad_crc=False):
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    if bad_crc:
        crc ^= 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_png(width, height, color_type=6, filter_type=0, pixels=None, idat_chunks=1,
             ihdr_overrides=None, corrupt_crc=False):
    """Build a PNG.

    - `pixels`: the samples as stored in the file (`width*height*channels` bytes;
      twice that for a forged 16-bit depth). Default: `default_pixels`.
    - `filter_type`: an int 0..4 for every row, or a sequence cycled by row. A
      value outside 0..4 writes that filter byte with the row left unfiltered
      (a forged file: no decoder may accept it).
    - `idat_chunks`: the zlib stream is split in exactly this many IDAT chunks.
    - `ihdr_overrides`: keys width, height, bit_depth, color_type, compression,
      filter_method, interlace replace the honest IHDR fields; the pixel data
      stays the honest data for `width`, `height` and `color_type`.
    - `corrupt_crc`: False; True or "IDAT" corrupts the CRC of the first IDAT;
      "IDAT-last" the last IDAT; "IHDR" the IHDR.
    """
    ihdr = {"width": width, "height": height, "bit_depth": 8, "color_type": color_type,
            "compression": 0, "filter_method": 0, "interlace": 0}
    ihdr.update(ihdr_overrides or {})
    sample_bytes = 2 if ihdr["bit_depth"] == 16 else 1
    channels = CHANNELS[color_type]
    bpp = channels * sample_bytes
    stride = width * bpp
    if pixels is None:
        pixels = default_pixels(width, height, channels, sample_bytes)
    if len(pixels) != stride * height:
        raise ValueError("pixels has %d bytes, %d expected" % (len(pixels), stride * height))

    filters = [filter_type] if isinstance(filter_type, int) else list(filter_type)
    raw = bytearray()
    prev = bytes(stride)
    for y in range(height):
        row = pixels[y * stride:(y + 1) * stride]
        ftype = filters[y % len(filters)]
        raw.append(ftype)
        raw += filter_row(ftype, row, prev, bpp) if 0 <= ftype <= 4 else row
        prev = row

    compressed = zlib.compress(bytes(raw), 6)
    if idat_chunks < 1 or len(compressed) < idat_chunks:
        raise ValueError("cannot split %d zlib bytes in %d IDAT chunks"
                         % (len(compressed), idat_chunks))
    cuts = [len(compressed) * i // idat_chunks for i in range(idat_chunks + 1)]

    ihdr_data = struct.pack(">IIBBBBB", ihdr["width"], ihdr["height"], ihdr["bit_depth"],
                            ihdr["color_type"], ihdr["compression"], ihdr["filter_method"],
                            ihdr["interlace"])
    out = bytearray(SIGNATURE)
    out += _chunk(b"IHDR", ihdr_data, bad_crc=corrupt_crc == "IHDR")
    if ihdr["color_type"] == 3:
        out += _chunk(b"PLTE", PALETTE)
    for i in range(idat_chunks):
        bad = ((corrupt_crc is True or corrupt_crc == "IDAT") and i == 0) or (
            corrupt_crc == "IDAT-last" and i == idat_chunks - 1)
        out += _chunk(b"IDAT", compressed[cuts[i]:cuts[i + 1]], bad_crc=bad)
    out += _chunk(b"IEND", b"")
    return bytes(out)


def png_with_idat(width, height, zlib_payload, color_type=6):
    """An honest 8-bit IHDR followed by ONE IDAT holding `zlib_payload` as given
    (valid CRCs): for streams that do not inflate to the expected size."""
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (SIGNATURE + _chunk(b"IHDR", ihdr_data) + _chunk(b"IDAT", zlib_payload)
            + _chunk(b"IEND", b""))


def read_chunks(png_bytes):
    """[(type, data)] of a well-formed PNG; ValueError on a bad signature, a
    truncated chunk or a bad CRC (it is for files the test trusts)."""
    if png_bytes[:8] != SIGNATURE:
        raise ValueError("bad signature")
    pos, out = 8, []
    while pos < len(png_bytes):
        if pos + 12 > len(png_bytes):
            raise ValueError("truncated chunk header at %d" % pos)
        (length,) = struct.unpack(">I", png_bytes[pos:pos + 4])
        ctype = png_bytes[pos + 4:pos + 8]
        end = pos + 8 + length
        if end + 4 > len(png_bytes):
            raise ValueError("truncated %r chunk" % ctype)
        data = png_bytes[pos + 8:end]
        (crc,) = struct.unpack(">I", png_bytes[end:end + 4])
        if crc != zlib.crc32(ctype + data) & 0xFFFFFFFF:
            raise ValueError("bad CRC in %r chunk" % ctype)
        out.append((ctype, data))
        pos = end + 4
    return out


def raw_stream(png_bytes):
    """The decompressed IDAT stream: filter byte + filtered row, for every row."""
    return zlib.decompress(b"".join(d for t, d in read_chunks(png_bytes) if t == b"IDAT"))


def raw_filter_bytes(png_bytes):
    """The filter byte of each row, read from the decompressed stream (so a
    factory that ignored the requested filter would show it here)."""
    ihdr = read_chunks(png_bytes)[0][1]
    width, height, depth, color = struct.unpack(">IIBB", ihdr[:10])
    row_len = 1 + width * CHANNELS[color] * (2 if depth == 16 else 1)
    stream = raw_stream(png_bytes)
    if len(stream) != row_len * height:
        raise ValueError("stream has %d bytes, %d expected" % (len(stream), row_len * height))
    return bytes(stream[y * row_len] for y in range(height))
