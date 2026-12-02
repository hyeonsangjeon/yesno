"""Tests for the pure-stdlib ISO/IEC 18004 QR code encoder."""

from __future__ import annotations

import pytest

from yesno.qr import encode_qr


@pytest.mark.parametrize(
    ("payload", "expected_version"),
    [
        ("hi", 1),
        ("http://127.0.0.1:8765/g/shorttok", 2),
        ("http://192.168.1.42:8765/g/abcdef0123456789abcdef0123456789", 4),
        ("https://box.tailnet.ts.net:8765/g/" + "a" * 75, 6),
        ("x" * 145, 7),
        ("z" * 260, 10),
    ],
)
def test_encode_qr_versions_and_finders(payload: str, expected_version: int) -> None:
    qr = encode_qr(payload)
    assert qr.version == expected_version
    expected_size = 17 + 4 * expected_version
    assert qr.size == expected_size
    assert len(qr.modules) == expected_size
    assert all(len(row) == expected_size for row in qr.modules)

    # Top-left, top-right, and bottom-left 7x7 finder outer border must be dark
    for top, left in ((0, 0), (0, expected_size - 7), (expected_size - 7, 0)):
        for i in range(7):
            assert qr.modules[top][left + i] is True
            assert qr.modules[top + 6][left + i] is True
            assert qr.modules[top + i][left] is True
            assert qr.modules[top + i][left + 6] is True
        # 3x3 solid dark center
        for dr in range(2, 5):
            for dc in range(2, 5):
                assert qr.modules[top + dr][left + dc] is True


def test_qr_render_terminal_and_svg() -> None:
    qr = encode_qr("http://127.0.0.1:8765/g/tok_1234567890")
    term = qr.render_terminal(border=2)
    lines = term.splitlines()
    assert len(lines) >= (qr.size + 4) // 2
    assert set(term) <= {"\n", " ", "\u2588", "\u2580", "\u2584"}

    svg = qr.render_svg(border=2, scale=3)
    assert svg.startswith("<svg ")
    assert "</svg>" in svg
    assert "<rect " in svg


def test_qr_rejects_oversized_payload() -> None:
    with pytest.raises(ValueError, match="too long"):
        encode_qr("a" * 300)
