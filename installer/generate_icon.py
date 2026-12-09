"""Generate a crisp multi-resolution Windows .ico badge for ViceClip Studio."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _encode_png(size: int, pixels: bytearray) -> bytes:
    rows = bytearray()
    stride = size * 4
    for y in range(size):
        rows.append(0)
        rows.extend(pixels[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _encode_bmp_dib(size: int, pixels: bytearray) -> bytes:
    # Classic 32-bit BGRA bottom-up DIB + 1-bit transparency AND mask for universal Windows ICO compatibility
    header = struct.pack("<IIIHHIIIIII", 40, size, size * 2, 1, 32, 0, size * size * 4, 0, 0, 0, 0)
    xor_rows = bytearray()
    for y in range(size - 1, -1, -1):
        for x in range(size):
            i = (y * size + x) * 4
            r, g, b, a = pixels[i], pixels[i + 1], pixels[i + 2], pixels[i + 3]
            xor_rows.extend((b, g, r, a))
    and_row_bytes = ((size + 31) // 32) * 4
    and_mask = bytes(and_row_bytes * size)
    return header + bytes(xor_rows) + and_mask


def _blend_pixel(buf: bytearray, size: int, x: int, y: int, r: int, g: int, b: int, alpha: float) -> None:
    if x < 0 or y < 0 or x >= size or y >= size or alpha <= 0.0:
        return
    a = min(1.0, max(0.0, alpha))
    idx = (y * size + x) * 4
    inv = 1.0 - a
    buf[idx] = int(buf[idx] * inv + r * a)
    buf[idx + 1] = int(buf[idx + 1] * inv + g * a)
    buf[idx + 2] = int(buf[idx + 2] * inv + b * a)
    buf[idx + 3] = min(255, max(buf[idx + 3], int(255 * a)))


def _rounded_rect_alpha(px: float, py: float, size: float, radius: float) -> float:
    cx = max(radius, min(size - radius, px))
    cy = max(radius, min(size - radius, py))
    dx = px - cx
    dy = py - cy
    dist = math.hypot(dx, dy) - radius
    return max(0.0, min(1.0, 0.8 - dist))


def _render_icon(size: int) -> bytearray:
    buf = bytearray(size * size * 4)
    radius = size * 0.20
    border = max(1.2, size * 0.055)

    for y in range(size):
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            outer_a = _rounded_rect_alpha(px, py, float(size), radius)
            if outer_a <= 0.0:
                continue
            # Obsidian background (#09090B)
            idx = (y * size + x) * 4
            buf[idx] = 9
            buf[idx + 1] = 9
            buf[idx + 2] = 11
            buf[idx + 3] = int(outer_a * 255)

            # Amber outer rim (#F59E0B) inside rounded edge
            inner_cx = max(radius, min(size - radius, px))
            inner_cy = max(radius, min(size - radius, py))
            edge_dist = radius - math.hypot(px - inner_cx, py - inner_cy)
            if 0.0 <= edge_dist <= border:
                rim_a = outer_a * min(1.0, (border - edge_dist + 0.8))
                _blend_pixel(buf, size, x, y, 245, 158, 11, rim_a * 0.92)

    # Stylized Play triangle (amber -> bright gold gradient) slightly right-of-center for optical balance
    left = size * 0.34
    right = size * 0.74
    top = size * 0.25
    bottom = size * 0.75
    mid_y = size * 0.50
    for y in range(size):
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            if left <= px <= right:
                t = (px - left) / max(1e-6, right - left)
                half_h = (1.0 - t) * (bottom - top) * 0.5
                dy = abs(py - mid_y)
                if dy <= half_h + 0.8:
                    cov = min(1.0, max(0.0, half_h - dy + 0.8))
                    r = int(245 + 10 * t)
                    g = int(158 + 70 * t)
                    b = int(11 + 80 * t)
                    _blend_pixel(buf, size, x, y, r, g, b, cov)

    # Subtle vertical recording slit accent on left of playhead (#FAFAFA)
    bar_x0 = size * 0.23
    bar_x1 = size * 0.29
    for y in range(int(size * 0.28), int(size * 0.72) + 1):
        for x in range(int(bar_x0) - 1, int(bar_x1) + 2):
            if bar_x0 <= x + 0.5 <= bar_x1 and size * 0.28 <= y + 0.5 <= size * 0.72:
                _blend_pixel(buf, size, x, y, 250, 250, 250, 0.95)
    return buf


def build_ico(out_path: Path) -> None:
    sizes = [16, 32, 48, 64, 256]
    images: list[tuple[int, bytes]] = []
    for sz in sizes:
        px = _render_icon(sz)
        data = _encode_png(sz, px) if sz >= 256 else _encode_bmp_dib(sz, px)
        images.append((sz, data))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for sz, data in images:
        dim_byte = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", dim_byte, dim_byte, 0, 0, 1, 32, len(data), offset))
        payload.extend(data)
        offset += len(data)

    out_path.write_bytes(header + bytes(entries) + bytes(payload))


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "viceclip.ico"
    build_ico(target)
    print(f"Generated {target} ({target.stat().st_size} bytes)")
