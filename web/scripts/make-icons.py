"""Generate solid #0f172a PWA icons using only the standard library."""

import struct
import zlib
from pathlib import Path

COLOR = (0x0F, 0x17, 0x2A)
PUBLIC = Path(__file__).resolve().parent.parent / "public"


def chunk(tag: bytes, data: bytes) -> bytes:
    body = tag + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def write_png(size: int, path: Path) -> None:
    raw = b"".join(b"\x00" + bytes(COLOR) * size for _ in range(size))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def main() -> None:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        path = PUBLIC / f"icon-{size}.png"
        write_png(size, path)
        print(f"{path} {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
