"""Pure-stdlib ISO/IEC 18004 QR Code encoder (Versions 1-10, ECC Level L, Byte mode).

Generates spec-compliant scannable QR codes with zero external dependencies,
supporting compact UTF-8 half-block terminal output and inline SVG rendering.
"""

from __future__ import annotations

from dataclasses import dataclass

# (version, ec_cw_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw, alignment_centers)
_VERSION_SPECS: tuple[tuple[int, int, int, int, int, int, tuple[int, ...]], ...] = (
    (1, 7, 1, 19, 0, 0, ()),
    (2, 10, 1, 34, 0, 0, (6, 18)),
    (3, 15, 1, 55, 0, 0, (6, 22)),
    (4, 20, 1, 80, 0, 0, (6, 26)),
    (5, 26, 1, 108, 0, 0, (6, 30)),
    (6, 18, 2, 68, 0, 0, (6, 34)),
    (7, 20, 2, 78, 0, 0, (6, 22, 38)),
    (8, 24, 2, 97, 0, 0, (6, 24, 42)),
    (9, 30, 2, 116, 0, 0, (6, 26, 46)),
    (10, 18, 2, 68, 2, 69, (6, 28, 50)),
)


def _gf_mul(a: int, b: int) -> int:
    """Multiply two elements in GF(256) modulo primitive polynomial 0x11d."""
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1D
        b >>= 1
    return result


def _rs_generator_poly(degree: int) -> list[int]:
    """Compute the Reed-Solomon generator polynomial of the requested degree."""
    poly = [1]
    root = 1
    for _ in range(degree):
        next_poly = [0] * (len(poly) + 1)
        for idx, coeff in enumerate(poly):
            next_poly[idx] ^= coeff
            next_poly[idx + 1] ^= _gf_mul(coeff, root)
        poly = next_poly
        root = _gf_mul(root, 2)
    return poly


def _rs_remainder(data: list[int], ec_count: int) -> list[int]:
    """Compute Reed-Solomon error-correction bytes for `data`."""
    gen = _rs_generator_poly(ec_count)
    rem = [0] * ec_count
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for idx in range(ec_count):
            rem[idx] ^= _gf_mul(gen[idx + 1], factor)
    return rem


def _append_bits(bits: list[int], value: int, length: int) -> None:
    for shift in range(length - 1, -1, -1):
        bits.append((value >> shift) & 1)


def _format_bits_ecc_l(mask_id: int) -> int:
    """Compute the 15-bit BCH(15,5) masked format info for ECC Level L (`01`)."""
    data = (0b01 << 3) | (mask_id & 0b111)
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version: int) -> int:
    """Compute the 18-bit Golay(18,6) version info for versions >= 7."""
    rem = version << 12
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= 0x1F25 << shift
    return (version << 12) | rem


def _mask_predicate(mask_id: int, row: int, col: int) -> bool:
    if mask_id == 0:
        return (row + col) % 2 == 0
    if mask_id == 1:
        return row % 2 == 0
    if mask_id == 2:
        return col % 3 == 0
    if mask_id == 3:
        return (row + col) % 3 == 0
    if mask_id == 4:
        return ((row // 2) + (col // 3)) % 2 == 0
    if mask_id == 5:
        return ((row * col) % 2) + ((row * col) % 3) == 0
    if mask_id == 6:
        return (((row * col) % 2) + ((row * col) % 3)) % 2 == 0
    return (((row + col) % 2) + ((row * col) % 3)) % 2 == 0


def _penalty_score(matrix: list[list[bool]]) -> int:
    """Compute the standard ISO/IEC 18004 4-rule mask penalty score."""
    size = len(matrix)
    penalty = 0

    # Rule 1: runs of 5+ same-color modules in rows & columns
    for r in range(size):
        run_color = matrix[r][0]
        run_len = 1
        for c in range(1, size):
            if matrix[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = matrix[r][c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    for c in range(size):
        run_color = matrix[0][c]
        run_len = 1
        for r in range(1, size):
            if matrix[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = matrix[r][c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of identical color
    for r in range(size - 1):
        for c in range(size - 1):
            v = matrix[r][c]
            if v == matrix[r][c + 1] == matrix[r + 1][c] == matrix[r + 1][c + 1]:
                penalty += 3

    # Rule 3: finder-like 1:1:3:1:1 patterns flanked by 4 light modules
    pat_a = (True, False, True, True, True, False, True, False, False, False, False)
    pat_b = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = tuple(matrix[r])
        for c in range(size - 10):
            seg = row[c : c + 11]
            if seg == pat_a or seg == pat_b:
                penalty += 40
    for c in range(size):
        col = tuple(matrix[r][c] for r in range(size))
        for r in range(size - 10):
            seg = col[r : r + 11]
            if seg == pat_a or seg == pat_b:
                penalty += 40

    # Rule 4: dark module balance deviation from 50%
    dark = sum(1 for row in matrix for cell in row if cell)
    total = size * size
    deviation = abs(dark * 100 - total * 50) // (total * 5)
    penalty += deviation * 10
    return penalty


@dataclass(frozen=True)
class QRCode:
    """Encoded QR Code matrix (True = dark module, False = light module)."""

    version: int
    mask_id: int
    modules: tuple[tuple[bool, ...], ...]

    @property
    def size(self) -> int:
        return len(self.modules)

    def render_terminal(self, border: int = 2, invert: bool = False) -> str:
        """Render a compact UTF-8 half-block QR code for terminals.

        Default (`invert=False`) assumes a dark terminal background and renders
        bright blocks for light modules so mobile cameras scan reliably.
        """
        size = self.size
        padded_size = size + 2 * border
        grid: list[list[bool]] = []
        for r in range(padded_size):
            row: list[bool] = []
            for c in range(padded_size):
                sr = r - border
                sc = c - border
                is_dark = self.modules[sr][sc] if (0 <= sr < size and 0 <= sc < size) else False
                # Paint light modules with bright glyph when invert=False (dark terminal).
                painted = is_dark if invert else (not is_dark)
                row.append(painted)
            grid.append(row)

        lines: list[str] = []
        for r in range(0, padded_size, 2):
            top = grid[r]
            bottom = grid[r + 1] if r + 1 < padded_size else [not invert] * padded_size
            chars: list[str] = []
            for t_px, b_px in zip(top, bottom, strict=True):
                if t_px and b_px:
                    chars.append("\u2588")  # FULL BLOCK
                elif t_px and not b_px:
                    chars.append("\u2580")  # UPPER HALF BLOCK
                elif not t_px and b_px:
                    chars.append("\u2584")  # LOWER HALF BLOCK
                else:
                    chars.append(" ")
            lines.append("".join(chars))
        return "\n".join(lines)

    def render_svg(self, border: int = 4, scale: int = 4) -> str:
        """Render a crisp standalone inline SVG QR code."""
        dim = (self.size + 2 * border) * scale
        rects: list[str] = []
        for r, row in enumerate(self.modules):
            for c, cell in enumerate(row):
                if cell:
                    x = (c + border) * scale
                    y = (r + border) * scale
                    rects.append(f'<rect x="{x}" y="{y}" width="{scale}" height="{scale}"/>')
        body = "".join(rects)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
            f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="#ffffff"/>'
            f'<g fill="#0f172a">{body}</g></svg>'
        )


def encode_qr(payload: str) -> QRCode:
    """Encode a UTF-8 string into an ISO/IEC 18004 QR Code (ECC Level L)."""
    raw = payload.encode("utf-8")
    selected = None
    for spec in _VERSION_SPECS:
        version, _, g1_b, g1_d, g2_b, g2_d, _ = spec
        total_data_cw = g1_b * g1_d + g2_b * g2_d
        count_bits = 8 if version <= 9 else 16
        capacity_bytes = (total_data_cw * 8 - 4 - count_bits) // 8
        if len(raw) <= capacity_bytes:
            selected = spec
            break
    if selected is None:
        raise ValueError(f"QR payload too long ({len(raw)} bytes; max 271 bytes).")

    version, ec_cw, g1_b, g1_d, g2_b, g2_d, align_centers = selected
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    count_bits = 8 if version <= 9 else 16

    # 1. Bit stream: mode (0100), byte count, payload bytes, terminator, pad bytes
    bits: list[int] = []
    _append_bits(bits, 0b0100, 4)
    _append_bits(bits, len(raw), count_bits)
    for b in raw:
        _append_bits(bits, b, 8)
    terminator = min(4, total_data_cw * 8 - len(bits))
    _append_bits(bits, 0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for bit in bits[i : i + 8]:
            val = (val << 1) | bit
        data_cw.append(val)

    pad_cycle = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_cycle[pad_idx % 2])
        pad_idx += 1

    # 2. Split into Reed-Solomon blocks and interleave data + EC codewords
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for block_count, block_len in ((g1_b, g1_d), (g2_b, g2_d)):
        for _ in range(block_count):
            block = data_cw[offset : offset + block_len]
            offset += block_len
            data_blocks.append(block)
            ec_blocks.append(_rs_remainder(block, ec_cw))

    codewords: list[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for block in data_blocks:
            if i < len(block):
                codewords.append(block[i])
    for i in range(ec_cw):
        for ec in ec_blocks:
            codewords.append(ec[i])

    # 3. Build function pattern matrix & reservation map
    size = 17 + 4 * version
    base = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        base[r][c] = dark
        is_func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_func(r, c, False)
                else:
                    dark = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    set_func(r, c, dark)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        dark = i % 2 == 0
        set_func(6, i, dark)
        set_func(i, 6, dark)

    # Alignment patterns (skip only the three finder-pattern corners)
    for r_center in align_centers:
        for c_center in align_centers:
            in_tl = r_center <= 8 and c_center <= 8
            in_tr = r_center <= 8 and c_center >= size - 9
            in_bl = r_center >= size - 9 and c_center <= 8
            if in_tl or in_tr or in_bl:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    set_func(r_center + dr, c_center + dc, dark)

    # Dark module
    set_func(4 * version + 9, 8, True)

    # Reserve format info modules
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
    for i in range(7):
        is_func[size - 1 - i][8] = True

    # Place version info for version >= 7
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r_tr = i // 3
            c_tr = size - 11 + (i % 3)
            set_func(r_tr, c_tr, bit)
            set_func(c_tr, r_tr, bit)

    # 4. Place interleaved data + EC bits in standard upward/downward zigzag
    stream_bits: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            stream_bits.append(bool((cw >> shift) & 1))

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[row][c]:
                    if bit_idx < len(stream_bits):
                        base[row][c] = stream_bits[bit_idx]
                        bit_idx += 1
                    else:
                        base[row][c] = False
        upward = not upward
        col -= 2

    # 5. Evaluate all 8 mask patterns and pick lowest ISO penalty
    best_mask = 0
    best_score = 10**9
    best_matrix: list[list[bool]] = base

    for mask_id in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_predicate(mask_id, r, c):
                    cand[r][c] = not cand[r][c]

        fmt = _format_bits_ecc_l(mask_id)
        tl_cols = (0, 1, 2, 3, 4, 5, 7, 8)
        for idx, c_pos in enumerate(tl_cols):
            cand[8][c_pos] = bool((fmt >> (14 - idx)) & 1)
        tl_rows = (7, 5, 4, 3, 2, 1, 0)
        for idx, r_pos in enumerate(tl_rows):
            cand[r_pos][8] = bool((fmt >> (6 - idx)) & 1)
        for idx in range(7):
            cand[size - 1 - idx][8] = bool((fmt >> (14 - idx)) & 1)
        for idx in range(8):
            cand[8][size - 8 + idx] = bool((fmt >> (7 - idx)) & 1)

        score = _penalty_score(cand)
        if score < best_score:
            best_score = score
            best_mask = mask_id
            best_matrix = cand

    return QRCode(
        version=version,
        mask_id=best_mask,
        modules=tuple(tuple(row) for row in best_matrix),
    )
