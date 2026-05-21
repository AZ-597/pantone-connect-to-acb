"""
acb.py — Adobe Photoshop Color Book (ACB) encoder and decoder.

Port of https://github.com/atesgoral/acb (TypeScript) to Python.
Format specification: https://ates.dev/pages/acb-spec/

Usage
-----
Decode:
    with open("book.acb", "rb") as f:
        book = decode_acb(f.read())

Encode:
    data: bytes = encode_acb(book)

See ColorBook and Color dataclasses for the expected structure.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Literal

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

ColorModel = Literal["RGB", "CMYK", "Lab"]

_COLOR_SPACE_TO_MODEL: dict[int, ColorModel] = {
    0: "RGB",
    2: "CMYK",
    7: "Lab",
}

_COLOR_MODEL_TO_SPACE: dict[ColorModel, int] = {v: k for k, v in _COLOR_SPACE_TO_MODEL.items()}

ACB_SIGNATURE = b"8BCB"
ACB_VERSION = 1


@dataclass
class Color:
    """A single color entry in a color book.

    Attributes
    ----------
    name:
        The color name (without prefix/suffix).
    code:
        6-character catalog code.  Padded with spaces if shorter.
    components:
        Component values for the color model:
        - RGB  → [r, g, b]         each 0–255
        - CMYK → [c, m, y, k]      each 0–100 (percentage)
        - Lab  → [L, a, b]         L 0–100, a/b −128–127
    """

    name: str
    code: str
    components: list[int | float]


@dataclass
class ColorBook:
    """An Adobe Color Book (.acb).

    Attributes
    ----------
    id:
        Unique 16-bit book identifier (stock Photoshop books start at 3000).
    title:
        Book title string.
    description:
        Book description / copyright string.
        Use ``^R`` for ® and ``^C`` for ©.
    color_name_prefix:
        Prefix prepended to every color name.
    color_name_postfix:
        Postfix appended to every color name.
    page_size:
        Colors per page (max 9 in Photoshop).
    page_key:
        Zero-based index of the color used as the page sample swatch.
    color_model:
        One of ``"RGB"``, ``"CMYK"``, ``"Lab"``.
    colors:
        List of :class:`Color` records.  Dummy (padding) records are
        *excluded* — the encoder re-inserts them automatically.
    spot:
        Optional spot/process identifier (``"spot"`` or ``"process"``).
        Present only in CS+ files.  ``None`` means the tail is absent.
    """

    id: int
    title: str
    description: str
    color_name_prefix: str
    color_name_postfix: str
    page_size: int
    page_key: int
    color_model: ColorModel
    colors: list[Color] = field(default_factory=list)
    spot: str | None = None  # "spot" | "process" | None


# ---------------------------------------------------------------------------
# Low-level read/write helpers
# ---------------------------------------------------------------------------

class _Reader:
    """Thin wrapper around a ``bytes`` object for sequential binary reading."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    @property
    def pos(self) -> int:
        return self._pos

    def remaining(self) -> int:
        return len(self._data) - self._pos

    def read(self, n: int) -> bytes:
        chunk = self._data[self._pos : self._pos + n]
        if len(chunk) < n:
            raise EOFError(
                f"Expected {n} bytes at offset {self._pos}, "
                f"got {len(chunk)}"
            )
        self._pos += n
        return chunk

    def read_uint16(self) -> int:
        return struct.unpack(">H", self.read(2))[0]

    def read_int16(self) -> int:
        return struct.unpack(">h", self.read(2))[0]

    def read_uint32(self) -> int:
        return struct.unpack(">I", self.read(4))[0]

    def read_pascal_utf16(self) -> str:
        """Read a Pascal-style UTF-16 BE string (uint32 length + chars)."""
        length = self.read_uint32()
        raw = self.read(length * 2)
        return raw.decode("utf-16-be")

    def read_bytes(self, n: int) -> bytes:
        return self.read(n)

    def try_read(self, n: int) -> bytes | None:
        """Non-raising version; returns None if not enough bytes remain."""
        if self.remaining() < n:
            return None
        return self.read(n)


class _Writer:
    """Accumulates binary data for writing."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []

    def write(self, data: bytes) -> None:
        self._parts.append(data)

    def write_uint16(self, value: int) -> None:
        self._parts.append(struct.pack(">H", value))

    def write_uint32(self, value: int) -> None:
        self._parts.append(struct.pack(">I", value))

    def write_pascal_utf16(self, s: str) -> None:
        encoded = s.encode("utf-16-be")
        self.write_uint32(len(s))  # length in characters, not bytes
        self.write(encoded)

    def getvalue(self) -> bytes:
        return b"".join(self._parts)


# ---------------------------------------------------------------------------
# Component encoding / decoding per colour model
# ---------------------------------------------------------------------------

def _decode_rgb(r: bytes) -> list[int]:
    return [r[0], r[1], r[2]]


def _decode_cmyk(r: bytes) -> list[int]:
    # Spec: component_pct = round((255 - byte) / 2.55)
    return [round((255 - r[i]) / 2.55) for i in range(4)]


def _decode_lab(r: bytes) -> list[int]:
    # L: round(byte / 2.55),  a: byte − 128,  b: byte − 128
    return [round(r[0] / 2.55), r[1] - 128, r[2] - 128]


def _encode_rgb(components: list) -> bytes:
    return bytes([int(components[0]), int(components[1]), int(components[2])])


def _encode_cmyk(components: list) -> bytes:
    # Inverse of decode: byte = round(255 − pct * 2.55)
    return bytes([round(255 - components[i] * 2.55) for i in range(4)])


def _encode_lab(components: list) -> bytes:
    l_byte = round(components[0] * 2.55)
    a_byte = int(components[1]) + 128
    b_byte = int(components[2]) + 128
    return bytes([l_byte, a_byte, b_byte])


_COMPONENT_BYTES: dict[ColorModel, int] = {"RGB": 3, "CMYK": 4, "Lab": 3}
_DECODE_FN = {"RGB": _decode_rgb, "CMYK": _decode_cmyk, "Lab": _decode_lab}
_ENCODE_FN = {"RGB": _encode_rgb, "CMYK": _encode_cmyk, "Lab": _encode_lab}


# ---------------------------------------------------------------------------
# Decoder
# ---------------------------------------------------------------------------

def decode_acb(data: bytes) -> ColorBook:
    """Decode raw ACB bytes into a :class:`ColorBook`.

    Parameters
    ----------
    data:
        The complete contents of an ``.acb`` file.

    Returns
    -------
    ColorBook
        Parsed color book.  Dummy (padding) color records are silently
        dropped.

    Raises
    ------
    ValueError
        If the signature or version is invalid.
    EOFError
        If the data is truncated.
    """
    r = _Reader(data)

    # --- Signature ---
    sig = r.read_bytes(4)
    if sig != ACB_SIGNATURE:
        raise ValueError(f"Invalid ACB signature: {sig!r}")

    # --- Version ---
    version = r.read_uint16()
    if version != ACB_VERSION:
        raise ValueError(f"Unsupported ACB version: {version} (expected {ACB_VERSION})")

    # --- Book identifier ---
    book_id = r.read_uint16()

    # --- Header strings ---
    title = r.read_pascal_utf16()
    prefix = r.read_pascal_utf16()
    postfix = r.read_pascal_utf16()
    description = r.read_pascal_utf16()

    # --- Numeric header fields ---
    color_count = r.read_uint16()
    page_size = r.read_uint16()
    page_key = r.read_uint16()
    color_space_id = r.read_uint16()

    color_model = _COLOR_SPACE_TO_MODEL.get(color_space_id)
    if color_model is None:
        raise ValueError(
            f"Unsupported color space identifier: {color_space_id}. "
            f"Supported: {list(_COLOR_SPACE_TO_MODEL.keys())}"
        )

    comp_bytes = _COMPONENT_BYTES[color_model]
    decode_components = _DECODE_FN[color_model]

    # --- Color records ---
    colors: list[Color] = []
    for _ in range(color_count):
        name = r.read_pascal_utf16()
        code_raw = r.read_bytes(6).decode("latin-1")

        if not name:
            # Dummy / padding record — skip remaining component bytes and continue
            r.read_bytes(comp_bytes)
            continue

        comp_raw = r.read_bytes(comp_bytes)
        components = decode_components(comp_raw)
        colors.append(Color(name=name, code=code_raw, components=components))

    # --- Optional spot/process tail (CS+) ---
    spot: str | None = None
    tail = r.try_read(8)
    if tail is not None:
        if tail == b"spflspot":
            spot = "spot"
        elif tail == b"spflproc":
            spot = "process"
        # else: unknown tail, ignore

    return ColorBook(
        id=book_id,
        title=title,
        description=description,
        color_name_prefix=prefix,
        color_name_postfix=postfix,
        page_size=page_size,
        page_key=page_key,
        color_model=color_model,
        colors=colors,
        spot=spot,
    )


# ---------------------------------------------------------------------------
# Encoder
# ---------------------------------------------------------------------------

def encode_acb(book: ColorBook) -> bytes:
    """Encode a :class:`ColorBook` into raw ACB bytes.

    Dummy padding records are inserted automatically at the end of the last
    page if it is not full.

    Parameters
    ----------
    book:
        The color book to encode.

    Returns
    -------
    bytes
        Binary contents ready to be written to a ``.acb`` file.
    """
    w = _Writer()

    encode_components = _ENCODE_FN[book.color_model]
    color_space_id = _COLOR_MODEL_TO_SPACE[book.color_model]
    comp_bytes = _COMPONENT_BYTES[book.color_model]

    # Calculate how many dummy records pad the last page
    n = len(book.colors)
    remainder = n % book.page_size
    padding_count = (book.page_size - remainder) % book.page_size
    total_count = n + padding_count

    # --- Header ---
    w.write(ACB_SIGNATURE)
    w.write_uint16(ACB_VERSION)
    w.write_uint16(book.id)
    w.write_pascal_utf16(book.title)
    w.write_pascal_utf16(book.color_name_prefix)
    w.write_pascal_utf16(book.color_name_postfix)
    w.write_pascal_utf16(book.description)
    w.write_uint16(total_count)
    w.write_uint16(book.page_size)
    w.write_uint16(book.page_key)
    w.write_uint16(color_space_id)

    # --- Color records ---
    null_components = bytes(comp_bytes)
    for color in book.colors:
        w.write_pascal_utf16(color.name)
        code = color.code.ljust(6)[:6]
        w.write(code.encode("latin-1"))
        w.write(encode_components(color.components))

    # --- Padding (dummy) records ---
    for _ in range(padding_count):
        w.write_uint32(0)  # empty name (length = 0)
        w.write(b"\x00" * 6)  # empty code
        w.write(null_components)

    # --- Optional spot/process tail ---
    if book.spot == "spot":
        w.write(b"spflspot")
    elif book.spot == "process":
        w.write(b"spflproc")

    return w.getvalue()


# ---------------------------------------------------------------------------
# CLI helper
# ---------------------------------------------------------------------------

def _cli() -> None:
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(
        description="Adobe Color Book (ACB) encoder / decoder"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    dec = sub.add_parser("decode", help="Decode an .acb file to JSON")
    dec.add_argument("input", nargs="?", help="Input .acb file (default: stdin)")
    dec.add_argument("output", nargs="?", help="Output JSON file (default: stdout)")

    enc = sub.add_parser("encode", help="Encode a JSON file to .acb")
    enc.add_argument("input", nargs="?", help="Input JSON file (default: stdin)")
    enc.add_argument("output", nargs="?", help="Output .acb file (default: stdout)")

    args = parser.parse_args()

    if args.cmd == "decode":
        src = open(args.input, "rb") if args.input else sys.stdin.buffer
        raw = src.read()
        if args.input:
            src.close()

        book = decode_acb(raw)

        result = {
            "id": book.id,
            "title": book.title,
            "description": book.description,
            "colorNamePrefix": book.color_name_prefix,
            "colorNamePostfix": book.color_name_postfix,
            "pageSize": book.page_size,
            "pageKey": book.page_key,
            "colorModel": book.color_model,
            "colors": [
                {"name": c.name, "code": c.code, "components": c.components}
                for c in book.colors
            ],
        }
        if book.spot is not None:
            result["spot"] = book.spot

        out_text = json.dumps(result, ensure_ascii=False, indent=2)

        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(out_text)
        else:
            sys.stdout.write(out_text + "\n")

    elif args.cmd == "encode":
        src = open(args.input, "r", encoding="utf-8") if args.input else sys.stdin
        data = json.load(src)
        if args.input:
            src.close()

        colors = [
            Color(
                name=c["name"],
                code=c["code"],
                components=c["components"],
            )
            for c in data["colors"]
        ]

        book = ColorBook(
            id=data["id"],
            title=data["title"],
            description=data["description"],
            color_name_prefix=data["colorNamePrefix"],
            color_name_postfix=data["colorNamePostfix"],
            page_size=data["pageSize"],
            page_key=data["pageKey"],
            color_model=data["colorModel"],
            colors=colors,
            spot=data.get("spot"),
        )

        raw = encode_acb(book)

        if args.output:
            with open(args.output, "wb") as f:
                f.write(raw)
        else:
            sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    _cli()
