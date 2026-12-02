"""Render a printable HTML sheet of checkpoint QR codes."""

import base64
import html
import os
import struct
import sys
import zlib
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "scripts-local")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import qrcode  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app.models import Checkpoint, Site  # noqa: E402

_CSS = """
body { font-family: system-ui, sans-serif; margin: 2rem; color: #111; }
.site + .site { page-break-before: always; }
h2 { border-bottom: 2px solid #111; padding-bottom: 0.25rem; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #999; padding: 0.5rem; text-align: left; vertical-align: middle; }
th { background: #eee; }
img { width: 120px; height: 120px; display: block; }
code { font-size: 0.8rem; word-break: break-all; }
"""


def _png_bytes(matrix: list[list[bool]], scale: int = 5) -> bytes:
    """Encode a QR module matrix as a 1-bit grayscale PNG."""
    modules = len(matrix)
    dimension = modules * scale
    raw = bytearray()
    for y in range(dimension):
        raw.append(0)  # filter type: none
        row = matrix[y // scale]
        for start in range(0, dimension, 8):
            byte = 0
            for bit in range(8):
                x = start + bit
                if x < dimension and not row[x // scale]:
                    byte |= 0x80 >> bit
            raw.append(byte)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", dimension, dimension, 1, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _data_uri(base_url: str, qr_token: str) -> str:
    code = qrcode.QRCode(border=4)
    code.add_data(f"{base_url}/{qr_token}")
    code.make(fit=True)
    return "data:image/png;base64," + base64.b64encode(_png_bytes(code.get_matrix())).decode("ascii")


def main(db_url: str | None = None, base_url: str | None = None, out_path: str | None = None) -> str:
    db_url = db_url or os.environ.get("DATABASE_URL") or "sqlite:///./dev.db"
    base_url = (base_url or os.environ.get("SCAN_BASE_URL") or "https://scan.example.invalid").rstrip("/")
    out = Path(out_path) if out_path else Path(__file__).resolve().parent / "out" / "qr-sheets.html"

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        sites = session.exec(select(Site).order_by(Site.name)).all()
        checkpoints = session.exec(select(Checkpoint).order_by(Checkpoint.name)).all()

    if not checkpoints:
        print(f"no checkpoints in {db_url}; run seed_data.py first")
        sys.exit(1)

    blocks: list[str] = []
    image_count = 0
    for site in sites:
        site_checkpoints = [checkpoint for checkpoint in checkpoints if checkpoint.site_id == site.id]
        if not site_checkpoints:
            continue
        rows = []
        for checkpoint in site_checkpoints:
            uri = _data_uri(base_url, checkpoint.qr_token)
            image_count += 1
            rows.append(
                f"<tr><td><img src='{uri}' alt='{html.escape(checkpoint.name)}'></td>"
                f"<td>{html.escape(checkpoint.name)}</td>"
                f"<td><code>{checkpoint.qr_token}</code></td></tr>"
            )
        blocks.append(
            f"<section class='site'><h2>{html.escape(site.name)}</h2>"
            "<table><thead><tr><th>QR code</th><th>Checkpoint</th><th>Token</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></section>"
        )

    document = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<title>Checkpoint QR sheets</title>"
        f"<style>{_CSS}</style></head><body>"
        "<h1>Checkpoint QR sheets</h1>"
        f"<p>Scan base URL: <code>{html.escape(base_url)}</code></p>"
        f"{''.join(blocks)}</body></html>"
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(document, encoding="utf-8")
    print(f"wrote {out} with {image_count} QR codes")
    return str(out)


if __name__ == "__main__":
    main()
