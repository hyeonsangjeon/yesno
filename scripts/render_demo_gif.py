"""Generate a crisp, lightweight Chrome-safe demo GIF for yesno README.

Output constraints: <= 720px width, <= 60 frames, <= 2 MiB, zero .mp4 artifacts.
Run via: `uv run --python 3.12 --extra assets python scripts/render_demo_gif.py`
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from yesno.qr import encode_qr  # noqa: E402

WIDTH = 720
HEIGHT = 420
TOTAL_FRAMES = 48
FRAME_DURATION_MS = 115
OUTPUT_GIF = REPO_ROOT / "docs" / "assets" / "yesno-hitl-demo.gif"

# Palette
BG = (11, 15, 23)
PANEL = (18, 24, 36)
PANEL_DARK = (10, 14, 21)
BORDER = (41, 55, 78)
TEXT = (238, 243, 251)
MUTED = (140, 159, 186)
GREEN = (16, 185, 129)
GREEN_BG = (16, 62, 50)
RED = (239, 68, 68)
RED_BG = (76, 26, 33)
AMBER = (245, 158, 11)
AMBER_BG = (74, 52, 18)
SKY = (56, 189, 248)
PHONE_BODY = (15, 21, 32)
PHONE_BEZEL = (51, 65, 85)


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


SANS_PATHS = [
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
SANS_BOLD_PATHS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
MONO_PATHS = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]
MONO_BOLD_PATHS = [
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]

FONT_TITLE = _load_font(SANS_BOLD_PATHS, 14)
FONT_LABEL = _load_font(SANS_BOLD_PATHS, 11)
FONT_SMALL = _load_font(SANS_PATHS, 11)
FONT_TINY = _load_font(SANS_PATHS, 10)
FONT_BTN = _load_font(SANS_BOLD_PATHS, 12)
FONT_MONO = _load_font(MONO_PATHS, 11)
FONT_MONO_SM = _load_font(MONO_PATHS, 10)
FONT_MONO_BOLD = _load_font(MONO_BOLD_PATHS, 11)

QR_MATRIX = encode_qr("http://192.168.1.42:8765/g/9fKx2mQv7pR4tW8z").modules


def _draw_qr(draw: ImageDraw.ImageDraw, x0: int, y0: int, cell_px: int = 2) -> None:
    size = len(QR_MATRIX)
    pad = 4
    total = size * cell_px + pad * 2
    draw.rounded_rectangle([x0, y0, x0 + total, y0 + total], radius=4, fill=(255, 255, 255))
    for r, row in enumerate(QR_MATRIX):
        for c, dark in enumerate(row):
            if dark:
                px = x0 + pad + c * cell_px
                py = y0 + pad + r * cell_px
                draw.rectangle([px, py, px + cell_px - 1, py + cell_px - 1], fill=(15, 23, 42))


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    fg: tuple[int, int, int],
    bg: tuple[int, int, int],
) -> int:
    bbox = draw.textbbox((0, 0), text, font=FONT_LABEL)
    tw = bbox[2] - bbox[0]
    w = tw + 14
    draw.rounded_rectangle([x, y, x + w, y + 19], radius=6, fill=bg)
    draw.text((x + 7, y + 3), text, fill=fg, font=FONT_LABEL)
    return x + w


def _render_frame(idx: int) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)

    # Top header banner
    draw.text((16, 11), "yesno", fill=TEXT, font=FONT_TITLE)
    draw.text(
        (68, 12),
        "// 1-Tap Mobile HITL Approval Gate for Claude Code & MCP",
        fill=MUTED,
        font=FONT_SMALL,
    )
    _draw_pill(draw, 588, 9, "FAIL-CLOSED", GREEN, GREEN_BG)

    # Scenario timing:
    # Phase A (frames 0..23): CRITICAL command -> tapped NO · DENY at frame 14
    # Phase B (frames 24..47): MEDIUM command -> tapped YES · APPROVE at frame 37
    phase_b = idx >= 24
    local_idx = idx - 24 if phase_b else idx
    tap_frame = 13
    tapped = local_idx >= tap_frame
    tap_ripple = tap_frame - 2 <= local_idx <= tap_frame + 2

    # --- LEFT PANEL: Terminal + Audit Log ---------------------------------
    tx0, ty0, tx1, ty1 = 16, 38, 434, 404
    draw.rounded_rectangle([tx0, ty0, tx1, ty1], radius=12, fill=PANEL, outline=BORDER, width=1)
    # Terminal title bar
    draw.rounded_rectangle([tx0, ty0, tx1, ty0 + 28], radius=12, fill=(24, 33, 49))
    draw.rectangle([tx0, ty0 + 16, tx1, ty0 + 28], fill=(24, 33, 49))
    draw.line([(tx0, ty0 + 28), (tx1, ty0 + 28)], fill=BORDER, width=1)
    for ci, col in enumerate(((239, 68, 68), (245, 158, 11), (16, 185, 129))):
        cx = tx0 + 14 + ci * 14
        draw.ellipse([cx - 4, ty0 + 10, cx + 4, ty0 + 18], fill=col)
    draw.text((tx0 + 62, ty0 + 8), "Claude Code  ·  PreToolUse Hook", fill=MUTED, font=FONT_TINY)

    # Terminal lines
    ly = ty0 + 40
    draw.text((tx0 + 12, ly), "$ yesno serve --host 0.0.0.0 --timeout 60", fill=SKY, font=FONT_MONO)
    ly += 18
    draw.text(
        (tx0 + 12, ly), "  Gate bound · 192-bit token · QR paired", fill=MUTED, font=FONT_MONO_SM
    )

    ly += 24
    if not phase_b:
        draw.text((tx0 + 12, ly), "> Claude Code calls Bash:", fill=TEXT, font=FONT_MONO_BOLD)
        ly += 17
        draw.rounded_rectangle(
            [tx0 + 12, ly, tx1 - 12, ly + 38], radius=7, fill=PANEL_DARK, outline=RED, width=1
        )
        draw.text(
            (tx0 + 20, ly + 6),
            "rm -rf ./dist && git push --force",
            fill=(252, 165, 165),
            font=FONT_MONO,
        )
        draw.text((tx0 + 20, ly + 21), "origin main", fill=(252, 165, 165), font=FONT_MONO)
        ly += 48
        if not tapped:
            dots = "." * ((local_idx // 2) % 4)
            draw.text(
                (tx0 + 12, ly),
                f"[yesno hook] CRITICAL · awaiting mobile tap{dots}",
                fill=AMBER,
                font=FONT_MONO_SM,
            )
        else:
            draw.text(
                (tx0 + 12, ly),
                "[yesno hook] BLOCKED (exit 2) · denied_by_human",
                fill=RED,
                font=FONT_MONO_BOLD,
            )
    else:
        draw.text((tx0 + 12, ly), "> Claude Code calls Bash:", fill=TEXT, font=FONT_MONO_BOLD)
        ly += 17
        draw.rounded_rectangle(
            [tx0 + 12, ly, tx1 - 12, ly + 38], radius=7, fill=PANEL_DARK, outline=GREEN, width=1
        )
        draw.text(
            (tx0 + 20, ly + 6),
            "pytest -q && git push origin",
            fill=(110, 231, 183),
            font=FONT_MONO,
        )
        draw.text((tx0 + 20, ly + 21), "feat/hitl-gate", fill=(110, 231, 183), font=FONT_MONO)
        ly += 48
        if not tapped:
            dots = "." * ((local_idx // 2) % 4)
            draw.text(
                (tx0 + 12, ly),
                f"[yesno hook] MEDIUM · awaiting mobile tap{dots}",
                fill=AMBER,
                font=FONT_MONO_SM,
            )
        else:
            draw.text(
                (tx0 + 12, ly),
                "[yesno hook] ALLOWED (exit 0) · approved_by_human",
                fill=GREEN,
                font=FONT_MONO_BOLD,
            )

    # Audit log section inside terminal
    ay = ty0 + 186
    draw.line([(tx0 + 12, ay), (tx1 - 12, ay)], fill=BORDER, width=1)
    draw.text(
        (tx0 + 12, ay + 8), "STRUCTURED AUDIT LOG (.yesno/audit.jsonl)", fill=MUTED, font=FONT_TINY
    )

    audit_box_y = ay + 24
    draw.rounded_rectangle(
        [tx0 + 12, audit_box_y, tx1 - 12, audit_box_y + 78],
        radius=7,
        fill=PANEL_DARK,
        outline=BORDER,
        width=1,
    )
    audit_lines: list[tuple[str, tuple[int, int, int]]] = [
        ('{"ev":"req","id":"req_9a1f","risk":"critical"}', MUTED),
    ]
    if (not phase_b and tapped) or phase_b:
        audit_lines.append(
            ('{"ev":"dec","id":"req_9a1f","dec":"denied","ms":1420}', RED),
        )
    if phase_b:
        audit_lines.append(
            ('{"ev":"req","id":"req_4c8b","risk":"medium"}', MUTED),
        )
    if phase_b and tapped:
        audit_lines.append(
            ('{"ev":"dec","id":"req_4c8b","dec":"approved","ms":910}', GREEN),
        )
    for i, (line, color) in enumerate(audit_lines):
        draw.text((tx0 + 18, audit_box_y + 7 + i * 17), line, fill=color, font=FONT_MONO_SM)

    # Bottom pairing strip with real mini QR
    qy = ty1 - 76
    _draw_qr(draw, tx0 + 14, qy + 2, cell_px=2)
    draw.text((tx0 + 96, qy + 10), "Scan to pair phone (zero CDN)", fill=TEXT, font=FONT_LABEL)
    draw.text(
        (tx0 + 96, qy + 28), "http://192.168.1.42:8765/g/9fKx...", fill=SKY, font=FONT_MONO_SM
    )
    draw.text((tx0 + 96, qy + 46), "Single-use nonce · SSE live push", fill=MUTED, font=FONT_TINY)

    # --- RIGHT PANEL: Mobile Phone 1-Tap Card -----------------------------
    px0, py0, px1, py1 = 452, 38, 704, 404
    draw.rounded_rectangle(
        [px0, py0, px1, py1], radius=26, fill=PHONE_BODY, outline=PHONE_BEZEL, width=2
    )
    # Phone notch
    draw.rounded_rectangle([px0 + 90, py0 + 8, px1 - 90, py0 + 18], radius=5, fill=(7, 10, 16))

    # App bar inside phone
    ix0, ix1 = px0 + 12, px1 - 12
    ay0 = py0 + 28
    draw.rounded_rectangle([ix0, ay0, ix1, ay0 + 30], radius=9, fill=PANEL, outline=BORDER, width=1)
    draw.text((ix0 + 10, ay0 + 8), "yesno // HITL", fill=TEXT, font=FONT_LABEL)
    draw.ellipse([ix1 - 46, ay0 + 11, ix1 - 38, ay0 + 19], fill=GREEN)
    draw.text((ix1 - 34, ay0 + 8), "LIVE", fill=GREEN, font=FONT_TINY)

    # Pending approval card
    cy0, cy1 = ay0 + 40, py1 - 66
    card_outline = RED if not phase_b else AMBER
    if tapped:
        card_outline = RED if not phase_b else GREEN
    draw.rounded_rectangle(
        [ix0, cy0, ix1, cy1], radius=14, fill=PANEL, outline=card_outline, width=2
    )

    # Badges + countdown
    if not phase_b:
        nx = _draw_pill(draw, ix0 + 10, cy0 + 10, "CRITICAL", (252, 165, 165), RED_BG)
    else:
        nx = _draw_pill(draw, ix0 + 10, cy0 + 10, "MEDIUM", (252, 211, 77), AMBER_BG)
    _draw_pill(draw, nx + 6, cy0 + 10, "Bash", TEXT, (30, 41, 59))

    rem_s = max(51.0, 60.0 - local_idx * 0.5) if not tapped else 0.0
    cd_text = f"{rem_s:.0f}s->DENY" if not tapped else ("DENIED" if not phase_b else "APPROVED")
    cd_col = AMBER if not tapped else (RED if not phase_b else GREEN)
    draw.text((ix1 - 66, cy0 + 13), cd_text, fill=cd_col, font=FONT_TINY)

    # Countdown progress bar
    bx0, by0, bx1 = ix0 + 10, cy0 + 36, ix1 - 10
    draw.rounded_rectangle([bx0, by0, bx1, by0 + 5], radius=3, fill=(30, 41, 59))
    pct = max(0.15, 1.0 - local_idx / 24.0) if not tapped else 1.0
    bar_col = AMBER if not tapped else (RED if not phase_b else GREEN)
    draw.rounded_rectangle(
        [bx0, by0, int(bx0 + (bx1 - bx0) * pct), by0 + 5], radius=3, fill=bar_col
    )

    # Command box inside card
    cmd_y0 = by0 + 14
    draw.rounded_rectangle(
        [ix0 + 10, cmd_y0, ix1 - 10, cmd_y0 + 52],
        radius=8,
        fill=PANEL_DARK,
        outline=BORDER,
        width=1,
    )
    if not phase_b:
        draw.text((ix0 + 16, cmd_y0 + 8), "rm -rf ./dist &&", fill=TEXT, font=FONT_MONO_SM)
        draw.text(
            (ix0 + 16, cmd_y0 + 23), "git push --force", fill=(252, 165, 165), font=FONT_MONO_SM
        )
        draw.text((ix0 + 16, cmd_y0 + 37), "origin main", fill=(252, 165, 165), font=FONT_MONO_SM)
    else:
        draw.text((ix0 + 16, cmd_y0 + 8), "pytest -q &&", fill=TEXT, font=FONT_MONO_SM)
        draw.text(
            (ix0 + 16, cmd_y0 + 23), "git push origin", fill=(110, 231, 183), font=FONT_MONO_SM
        )
        draw.text(
            (ix0 + 16, cmd_y0 + 37), "feat/hitl-gate", fill=(110, 231, 183), font=FONT_MONO_SM
        )

    # Diff / context preview
    diff_y0 = cmd_y0 + 60
    draw.rounded_rectangle(
        [ix0 + 10, diff_y0, ix1 - 10, diff_y0 + 46],
        radius=8,
        fill=PANEL_DARK,
        outline=BORDER,
        width=1,
    )
    if not phase_b:
        draw.text(
            (ix0 + 16, diff_y0 + 6), "@@ protected branch main @@", fill=SKY, font=FONT_MONO_SM
        )
        draw.text(
            (ix0 + 16, diff_y0 + 20),
            "- 3 commits rewritten",
            fill=(252, 165, 165),
            font=FONT_MONO_SM,
        )
        draw.text((ix0 + 16, diff_y0 + 33), "cwd: /workspace/app", fill=MUTED, font=FONT_MONO_SM)
    else:
        draw.text((ix0 + 16, diff_y0 + 6), "@@ feat/hitl-gate @@", fill=SKY, font=FONT_MONO_SM)
        draw.text(
            (ix0 + 16, diff_y0 + 20),
            "+ all checks passing",
            fill=(110, 231, 183),
            font=FONT_MONO_SM,
        )
        draw.text((ix0 + 16, diff_y0 + 33), "cwd: /workspace/app", fill=MUTED, font=FONT_MONO_SM)

    # 1-Tap NO / YES buttons
    btn_y0 = cy1 - 54
    btn_y1 = cy1 - 10
    mid = (ix0 + ix1) // 2
    no_box = [ix0 + 10, btn_y0, mid - 5, btn_y1]
    yes_box = [mid + 5, btn_y0, ix1 - 10, btn_y1]

    no_fill = RED if (not tapped or not phase_b) else (62, 34, 42)
    yes_fill = GREEN if (not tapped or phase_b) else (24, 58, 49)

    draw.rounded_rectangle(no_box, radius=10, fill=no_fill)
    draw.rounded_rectangle(yes_box, radius=10, fill=yes_fill)
    for box, label in ((no_box, "NO · DENY"), (yes_box, "YES · OK")):
        bb = draw.textbbox((0, 0), label, font=FONT_BTN)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tx = box[0] + (box[2] - box[0] - tw) // 2
        ty = box[1] + (box[3] - box[1] - th) // 2 - 1
        draw.text((tx, ty), label, fill=(255, 255, 255), font=FONT_BTN)

    # Tap ripple indicator
    if tap_ripple:
        target = no_box if not phase_b else yes_box
        cx = (target[0] + target[2]) // 2
        cy = (target[1] + target[3]) // 2
        radius = 12 + (local_idx - (tap_frame - 2)) * 4
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            outline=(255, 255, 255),
            width=2,
        )

    # Result status pill at bottom of phone
    fy0 = cy1 + 10
    if not tapped:
        draw.text(
            (ix0 + 18, fy0 + 10),
            "1-tap decides · timeout auto-DENYs",
            fill=MUTED,
            font=FONT_TINY,
        )
    elif not phase_b:
        draw.rounded_rectangle([ix0, fy0, ix1, fy0 + 36], radius=10, fill=RED_BG, outline=RED)
        draw.text(
            (ix0 + 24, fy0 + 10),
            "DENIED in 1.4s · Hook exit 2",
            fill=(252, 165, 165),
            font=FONT_LABEL,
        )
    else:
        draw.rounded_rectangle([ix0, fy0, ix1, fy0 + 36], radius=10, fill=GREEN_BG, outline=GREEN)
        draw.text(
            (ix0 + 20, fy0 + 10),
            "APPROVED in 0.9s · Hook exit 0",
            fill=(110, 231, 183),
            font=FONT_LABEL,
        )

    return img


def main() -> None:
    OUTPUT_GIF.parent.mkdir(parents=True, exist_ok=True)
    frames = [_render_frame(i) for i in range(TOTAL_FRAMES)]
    # Build a single shared 128-color palette across key frames for tiny, crisp GIF encoding
    composite = Image.new("RGB", (WIDTH, HEIGHT * 4))
    for i, idx in enumerate((0, 14, 24, 38)):
        composite.paste(frames[idx], (0, i * HEIGHT))
    shared_palette = composite.quantize(
        colors=128,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )
    quantized = [
        frame.quantize(palette=shared_palette, dither=Image.Dither.NONE) for frame in frames
    ]
    quantized[0].save(
        OUTPUT_GIF,
        save_all=True,
        append_images=quantized[1:],
        duration=FRAME_DURATION_MS,
        loop=0,
        optimize=True,
    )
    size_kb = OUTPUT_GIF.stat().st_size / 1024.0
    print(f"Generated {OUTPUT_GIF} ({WIDTH}x{HEIGHT}, {TOTAL_FRAMES} frames, {size_kb:.1f} KiB)")


if __name__ == "__main__":
    main()
