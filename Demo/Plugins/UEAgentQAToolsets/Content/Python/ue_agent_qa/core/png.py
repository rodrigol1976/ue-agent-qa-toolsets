"""PNG decoding and encoding with the standard library only (zlib, struct, hashlib and typing).

Decodes what the engine writes: 8-bit depth, colour type 2 (RGB) or 6 (RGBA), no
interlace, the five filters, the zlib stream split across any number of IDAT chunks,
and the CRC of every chunk checked. Palette, 16-bit, grayscale and interlaced images
are refused with a ``PngError`` that names the cause.

A PNG is untrusted data: the sides and the raw size are checked right after the IHDR,
before inflating, and the stream is inflated with a limit, so it can never grow past
the size the IHDR announces.

Encodes RGBA8 with filter 0 on every row and zlib level 6.

Determinism is checked on the sha256 of the decoded pixels (``pixels_sha256``), never
on the PNG bytes: zlib output changes between versions.
"""
import hashlib
import struct
import zlib
from typing import NamedTuple

MAX_SIDE = 16384
MAX_RAW_BYTES = 256 * 1024 * 1024  # of RGBA8: 268,435,456 bytes

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PngError(ValueError):
    """A PNG that is refused; the message names the cause."""


class Image(NamedTuple):
    """Decoded image: ``pixels`` is RGBA8, row by row, ``width*height*4`` bytes."""

    width: int
    height: int
    pixels: bytes


def check_dimensions(width, height):
    """Raise ``PngError`` unless both sides are within 1..16384 and RGBA8 fits in 256 MiB."""
    if width < 1 or height < 1:
        raise PngError("image side below 1: %dx%d" % (width, height))
    if width > MAX_SIDE or height > MAX_SIDE:
        raise PngError("image too large: %dx%d, a side is above %d" % (width, height, MAX_SIDE))
    if width * height * 4 > MAX_RAW_BYTES:
        raise PngError("image too large: %dx%d RGBA8 is above %d bytes"
                       % (width, height, MAX_RAW_BYTES))


def decode_png(data):
    """Decode an 8-bit RGB or RGBA PNG into an RGBA8 ``Image`` (RGB gets alpha 255)."""
    if data[:len(_SIGNATURE)] != _SIGNATURE:
        raise PngError("bad PNG signature")
    chunks = _read_chunks(data)
    chunk_type, ihdr = next(chunks)
    if chunk_type != b"IHDR" or len(ihdr) != 13:
        raise PngError("the first chunk is not a 13-byte IHDR")
    width, height, depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr)
    check_dimensions(width, height)
    _check_format(depth, color_type, compression, filter_method, interlace)
    idat = []
    for chunk_type, payload in chunks:
        if chunk_type == b"IDAT":
            idat.append(payload)
        elif chunk_type[0] & 0x20 == 0 and chunk_type not in (b"PLTE", b"IEND"):
            raise PngError("unknown or repeated critical chunk %r" % (chunk_type,))
    stream = b"".join(idat)
    bpp = 4 if color_type == 6 else 3
    raw = _inflate(stream, height * (1 + width * bpp))
    pixels = _unfilter(raw, width * bpp, height, bpp)
    if bpp == 3:
        pixels = _rgb_to_rgba(pixels, width * height)
    return Image(width, height, bytes(pixels))


def encode_png(width, height, pixels):
    """Encode RGBA8 ``pixels`` (row by row) as a PNG: filter 0 on every row, zlib level 6."""
    check_dimensions(width, height)
    stride = width * 4
    if len(pixels) != stride * height:
        raise PngError("pixels has %d bytes, %d expected for %dx%d RGBA8"
                       % (len(pixels), stride * height, width, height))
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (_SIGNATURE + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + _chunk(b"IEND", b""))


def pixels_sha256(image):
    """Hex sha256 of ``image.pixels``."""
    return hashlib.sha256(image.pixels).hexdigest()


def _chunk(chunk_type, payload):
    return (struct.pack(">I", len(payload)) + chunk_type + payload
            + struct.pack(">I", zlib.crc32(chunk_type + payload)))


def _read_chunks(data):
    """Yield ``(type, payload)`` of each chunk after the signature, CRC checked, up to IEND."""
    pos = len(_SIGNATURE)
    while True:
        if pos + 8 > len(data):
            raise PngError("truncated file: it ends at byte %d, before the IEND chunk" % len(data))
        length, chunk_type = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 8 + length
        if end + 4 > len(data):
            raise PngError("truncated %r chunk: %d data bytes announced" % (chunk_type, length))
        payload = data[pos + 8:end]
        (crc,) = struct.unpack(">I", data[end:end + 4])
        if zlib.crc32(chunk_type + payload) != crc:
            raise PngError("bad CRC in %r chunk" % (chunk_type,))
        yield chunk_type, payload
        if chunk_type == b"IEND":
            return
        pos = end + 4


def _check_format(depth, color_type, compression, filter_method, interlace):
    if color_type == 3:
        raise PngError("palette images (colour type 3) are not supported")
    if color_type in (0, 4):
        raise PngError("grayscale images (colour type %d) are not supported" % color_type)
    if color_type not in (2, 6):
        raise PngError("invalid colour type %d" % color_type)
    if depth == 16:
        raise PngError("16-bit images are not supported, only 8-bit")
    if depth != 8:
        raise PngError("invalid bit depth %d for colour type %d" % (depth, color_type))
    if compression != 0 or filter_method != 0:
        raise PngError("unknown compression method %d or filter method %d"
                       % (compression, filter_method))
    if interlace == 1:
        raise PngError("interlaced images are not supported")
    if interlace != 0:
        raise PngError("invalid interlace method %d" % interlace)


def _inflate(stream, expected):
    """Inflate the IDAT stream to exactly ``expected`` bytes, never more than one past it."""
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(stream, expected + 1)
    except zlib.error as exc:
        raise PngError("corrupt zlib stream in IDAT: %s" % exc) from exc
    if len(raw) > expected:
        raise PngError("the IDAT stream inflates past the expected %d bytes" % expected)
    if len(raw) < expected or not inflater.eof:
        raise PngError("truncated IDAT stream: %d of %d bytes" % (len(raw), expected))
    return raw


def _unfilter(raw, stride, height, bpp):
    """Undo the filter of each row (PNG specification, "Filter algorithms")."""
    out = bytearray(stride * height)
    prev = bytearray(stride)  # the row above the first one is all zeros
    for y in range(height):
        start = y * (1 + stride)
        filter_type = raw[start]
        row = bytearray(raw[start + 1:start + 1 + stride])
        if filter_type == 1:  # Sub
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filter_type == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif filter_type == 3:  # Average
            for i in range(bpp):
                row[i] = (row[i] + (prev[i] >> 1)) & 0xFF
            for i in range(bpp, stride):
                row[i] = (row[i] + ((row[i - bpp] + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:  # Paeth; with no left pixel, the predictor is the one above
            for i in range(bpp):
                row[i] = (row[i] + prev[i]) & 0xFF
            for i in range(bpp, stride):
                a, b, c = row[i - bpp], prev[i], prev[i - bpp]
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                if pa <= pb and pa <= pc:
                    predictor = a
                elif pb <= pc:
                    predictor = b
                else:
                    predictor = c
                row[i] = (row[i] + predictor) & 0xFF
        elif filter_type != 0:
            raise PngError("invalid filter type %d in row %d" % (filter_type, y))
        out[y * stride:(y + 1) * stride] = row
        prev = row
    return out


def _rgb_to_rgba(rgb, pixel_count):
    rgba = bytearray(b"\xff") * (pixel_count * 4)
    for channel in range(3):
        rgba[channel::4] = rgb[channel::3]
    return rgba
