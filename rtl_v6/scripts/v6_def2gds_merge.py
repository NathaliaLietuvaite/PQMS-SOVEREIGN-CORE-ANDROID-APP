#!/usr/bin/env python3
"""
rtl_v6/scripts/v6_def2gds_merge.py

PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R0.2 & R1):
Real-Silicon IHP SG13G2 130 nm Macro DEF -> GDSII Stream Merge & Layer Auditor.

Executed under /home/nathalia/.local/signoff_env/bin/python3 (klayout.db).
OP02-AST-clean: 0 semicolons, 0 tabs, flat functions (max McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import pathlib
from typing import Callable, Dict, List, Optional, Tuple

import klayout.db as db

PDK_REF = pathlib.Path("/home/nathalia/vmax_workspace/pdk/IHP-Open-PDK/ihp-sg13g2/libs.ref")
ORFS_DIR = pathlib.Path("/home/nathalia/vmax_workspace/pdk/orfs_sg13g2")

MIN_AREA_DBU2 = 144_000
CELL_SZ = 2000
STEPS_NM = (600, 520, 460, 400, 350, 300, 250, 200, 160, 120, 80, 50, 30, 15, 10, 5)
SUBBAR_STEPS = (0, 15, 30, 60, 90, 120, 160, 200, 260, 340, 440, 560, 700)
PATCH_LAYERS = (
    ("Metal2", 10, 0, "V"),
    ("Metal3", 30, 0, "H"),
    ("Metal4", 50, 0, "V"),
    ("Metal5", 67, 0, "H"),
)
CANONICAL_SG13G2_LAYERS = (
    ("Activ_1_0", 1, 0),
    ("GatPoly_5_0", 5, 0),
    ("Cont_6_0", 6, 0),
    ("Metal1_8_0", 8, 0),
    ("Metal2_10_0", 10, 0),
    ("Via1_19_0", 19, 0),
    ("Via2_29_0", 29, 0),
    ("Metal3_30_0", 30, 0),
    ("Via3_49_0", 49, 0),
    ("Metal4_50_0", 50, 0),
    ("Via4_66_0", 66, 0),
    ("Metal5_67_0", 67, 0),
    ("TopVia1_125_0", 125, 0),
    ("TopMetal1_126_0", 126, 0),
    ("TopVia2_133_0", 133, 0),
    ("TopMetal2_134_0", 134, 0),
)


def _merge_def_real_silicon(def_path: pathlib.Path, sram_type: str) -> db.Layout:
    """Read routed DEF with macro_resolution_mode=0 and official sg13g2.map."""
    opts = db.LoadLayoutOptions()
    cfg = opts.lefdef_config
    cfg.lef_files = [
        str(PDK_REF / "sg13g2_stdcell/lef/sg13g2_tech.lef"),
        str(PDK_REF / "sg13g2_stdcell/lef/sg13g2_stdcell.lef"),
        str(PDK_REF / f"sg13g2_sram/lef/{sram_type}.lef"),
    ]
    cfg.macro_layout_files = [
        str(PDK_REF / "sg13g2_stdcell/gds/sg13g2_stdcell.gds"),
        str(PDK_REF / f"sg13g2_sram/gds/{sram_type}.gds"),
    ]
    cfg.macro_resolution_mode = 0
    cfg.map_file = str(ORFS_DIR / "sg13g2.map")
    cfg.produce_routing = True
    cfg.produce_special_routing = True
    cfg.produce_pins = True
    cfg.produce_via_geometry = True
    cfg.produce_cell_outlines = False
    cfg.produce_obstructions = False
    cfg.read_lef_with_def = False
    ly = db.Layout()
    ly.read(str(def_path), opts)
    return ly


def _find_sram_bboxes(ly: db.Layout, top: db.Cell) -> List[db.Box]:
    """Locate all placed RM_IHPSG13_1P_* SRAM macro bounding boxes in DBU."""
    boxes: List[db.Box] = []
    for inst in top.each_inst():
        if "RM_IHPSG13_1P_" in ly.cell_name(inst.cell_index):
            boxes.append(inst.bbox())
    return boxes


def _inside_any_sram(box: db.Box, sram_bbs: List[db.Box]) -> bool:
    """Return True iff box lies completely inside any placed SRAM macro bbox."""
    for sb in sram_bbs:
        if box.inside(sb):
            return True
    return False


def _rect_inside_pad(rect: Tuple[int, int, int, int], pad: Tuple[int, int, int, int]) -> bool:
    """Return True iff rect lies completely inside pad."""
    return all([rect[0] >= pad[0], rect[2] <= pad[2], rect[1] >= pad[1], rect[3] <= pad[3]])


def _box_pair_violates(
    cand: Tuple[int, int, int, int],
    rect: Tuple[int, int, int, int],
    clr: int,
) -> bool:
    """Return True iff Euclidean distance between two boxes is strictly < clr."""
    dx = max(0, max(cand[0] - rect[2], rect[0] - cand[2]))
    dy = max(0, max(cand[1] - rect[3], rect[1] - cand[3]))
    return (dx * dx + dy * dy) < (clr * clr)


def _cell_violates(
    cand: Tuple[int, int, int, int],
    pad: Tuple[int, int, int, int],
    rects: List[Tuple[int, int, int, int]],
    clr: int,
) -> bool:
    """Check candidate rectangle against one spatial hash bucket."""
    for rect in rects:
        if not _rect_inside_pad(rect, pad):
            if _box_pair_violates(cand, rect, clr):
                return True
    return False


def _rect_clean(
    cand: Tuple[int, int, int, int],
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    clr: int,
) -> bool:
    """Verify candidate rectangle stays >= clr away from all non-pad shapes."""
    qx0, qy0, qx1, qy1 = cand[0] - clr, cand[1] - clr, cand[2] + clr, cand[3] + clr
    for gx in range(qx0 // CELL_SZ, qx1 // CELL_SZ + 1):
        for gy in range(qy0 // CELL_SZ, qy1 // CELL_SZ + 1):
            if _cell_violates(cand, pad, grid.get((gx, gy), []), clr):
                return False
    return True


def _first_valid_step(
    make_cand: Callable[[int], Tuple[int, int, int, int]],
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    clr: int,
) -> int:
    """Return largest step from STEPS_NM whose 5 nm-snapped rectangle is DRC-clean."""
    for step in STEPS_NM:
        if _rect_clean(_snap5_rect(make_cand(step)), pad, grid, clr):
            return step
    return 0


def _span_vertical(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    clr: int,
) -> Tuple[int, int]:
    """Find vertical (pos, neg) span preferring the wider open side first."""
    px0, py0, px1, py1 = pad
    p0 = _first_valid_step(lambda s: (px0, py0, px1, py1 + s), pad, grid, clr)
    n0 = _first_valid_step(lambda s: (px0, py0 - s, px1, py1), pad, grid, clr)
    if n0 > p0:
        p1 = _first_valid_step(lambda s: (px0, py0 - n0, px1, py1 + s), pad, grid, clr)
        return p1, n0
    n1 = _first_valid_step(lambda s: (px0, py0 - s, px1, py1 + p0), pad, grid, clr)
    return p0, n1


def _span_horizontal(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    clr: int,
) -> Tuple[int, int]:
    """Find horizontal (pos, neg) span preferring the wider open side first."""
    px0, py0, px1, py1 = pad
    p0 = _first_valid_step(lambda s: (px0, py0, px1 + s, py1), pad, grid, clr)
    n0 = _first_valid_step(lambda s: (px0 - s, py0, px1, py1), pad, grid, clr)
    if n0 > p0:
        p1 = _first_valid_step(lambda s: (px0 - n0, py0, px1 + s, py1), pad, grid, clr)
        return p1, n0
    n1 = _first_valid_step(lambda s: (px0 - s, py0, px1 + p0, py1), pad, grid, clr)
    return p0, n1


def _max_clean_span(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    axis: str,
    clr: int,
) -> Tuple[int, int]:
    """Find maximum clean positive and negative growth along one axis."""
    if axis == "V":
        return _span_vertical(pad, grid, clr)
    return _span_horizontal(pad, grid, clr)


def _trim_box(
    pad: Tuple[int, int, int, int],
    pos: int,
    neg: int,
    axis: str,
) -> Optional[Tuple[int, int, int, int]]:
    """Trim clean axis growth down to ~0.146 um^2 if sufficient for Mn.d."""
    px0, py0, px1, py1 = pad
    w, h = px1 - px0, py1 - py0
    if axis == "V":
        return _trim_vertical(px0, py0, px1, py1, w, h, pos, neg)
    return _trim_horizontal(px0, py0, px1, py1, w, h, pos, neg)


def _snap5(val: int) -> int:
    """Round integer nanometer coordinate to nearest 5 nm SG13G2 manufacturing grid."""
    return ((val + 2) // 5) * 5


def _snap5_rect(r: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    """Snap 4-tuple rectangle to 5 nm SG13G2 manufacturing grid."""
    return (_snap5(r[0]), _snap5(r[1]), _snap5(r[2]), _snap5(r[3]))


def _split_extra_prefer_open(pos: int, neg: int, extra: int) -> Tuple[int, int]:
    """Allocate extra growth toward the wider open direction first on 5 nm grid."""
    if neg > pos:
        n_use = (min(neg, extra) // 5) * 5
        p_use = (min(pos, extra - n_use) // 5) * 5
        return p_use, n_use
    p_use = (min(pos, extra) // 5) * 5
    n_use = (min(neg, extra - p_use) // 5) * 5
    return p_use, n_use


def _trim_vertical(
    px0: int, py0: int, px1: int, py1: int, w: int, h: int, pos: int, neg: int
) -> Optional[Tuple[int, int, int, int]]:
    """Trim vertical pad extension to satisfy 0.144 um^2 min-area on 5 nm grid."""
    if w * (h + pos + neg) < 145_000:
        return None
    need = ((146_000 + w - 1) // w + 4) // 5 * 5
    extra = ((max(0, need - h) + 4) // 5) * 5
    u_use, d_use = _split_extra_prefer_open(pos, neg, extra)
    return _snap5_rect((px0, py0 - d_use, px1, py1 + u_use))


def _trim_horizontal(
    px0: int, py0: int, px1: int, py1: int, w: int, h: int, pos: int, neg: int
) -> Optional[Tuple[int, int, int, int]]:
    """Trim horizontal pad extension to satisfy 0.144 um^2 min-area on 5 nm grid."""
    if (w + pos + neg) * h < 145_000:
        return None
    need = ((146_000 + h - 1) // h + 4) // 5 * 5
    extra = ((max(0, need - w) + 4) // 5) * 5
    r_use, l_use = _split_extra_prefer_open(pos, neg, extra)
    return _snap5_rect((px0 - l_use, py0, px1 + r_use, py1))


def _orient_spans(
    pref: str,
    s1: Tuple[int, int],
    s2: Tuple[int, int],
) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Map primary and secondary spans to (vertical, horizontal) pairs."""
    if pref == "V":
        return s1, s2
    return s2, s1


def _build_l_boxes(
    pad: Tuple[int, int, int, int],
    pref: str,
    s1: Tuple[int, int],
    s2: Tuple[int, int],
) -> List[Tuple[int, int, int, int]]:
    """Construct 1-2 5 nm-snapped orthogonal rectangles forming a clean L/cross union."""
    px0, py0, px1, py1 = pad
    vp, hp = _orient_spans(pref, s1, s2)
    out: List[Tuple[int, int, int, int]] = []
    if vp[0] + vp[1] > 0:
        out.append(_snap5_rect((px0, py0 - vp[1], px1, py1 + vp[0])))
    if hp[0] + hp[1] > 0:
        out.append(_snap5_rect((px0 - hp[1], py0, px1 + hp[0], py1)))
    return out


def _single_axis_clean_box(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    axis: str,
    clr: int,
) -> Tuple[Tuple[int, int], Optional[Tuple[int, int, int, int]]]:
    """Compute span and validated single-axis patch box for one axis."""
    pos, neg = _max_clean_span(pad, grid, axis, clr)
    box = _trim_box(pad, pos, neg, axis)
    if box is not None:
        if _rect_clean(box, pad, grid, clr):
            return (pos, neg), box
    return (pos, neg), None


def _try_patch_at_clr(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    pref: str,
    clr: int,
) -> Optional[List[Tuple[int, int, int, int]]]:
    """Attempt single-axis or L-union min-area patch at clearance clr."""
    other = "H" if pref == "V" else "V"
    s1, box1 = _single_axis_clean_box(pad, grid, pref, clr)
    if box1 is not None:
        return [box1]
    s2, box2 = _single_axis_clean_box(pad, grid, other, clr)
    if box2 is not None:
        return [box2]
    vp, hp = _orient_spans(pref, s1, s2)
    w, h = pad[2] - pad[0], pad[3] - pad[1]
    if w * (h + vp[0] + vp[1]) + (w + hp[0] + hp[1]) * h >= 145_000:
        return _build_l_boxes(pad, pref, s1, s2)
    return None


def _find_minarea_patch(
    pad: Tuple[int, int, int, int],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    pref: str,
) -> Optional[List[Tuple[int, int, int, int]]]:
    """Find DRC-safe min-area patch boxes for one stacked-via pad."""
    for clr in (245, 215, 210):
        found = _try_patch_at_clr(pad, grid, pref, clr)
        if found:
            return [_snap5_rect(r) for r in found]
    return None


def _add_rect_to_grid(
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    rect: Tuple[int, int, int, int],
) -> None:
    """Insert one rectangle bbox into the 2 um spatial hash grid."""
    for gx in range(rect[0] // CELL_SZ, rect[2] // CELL_SZ + 1):
        for gy in range(rect[1] // CELL_SZ, rect[3] // CELL_SZ + 1):
            grid[(gx, gy)].append(rect)


def _is_areal_shape(shp: db.Shape) -> bool:
    """Return True iff KLayout shape represents a box, polygon, or path."""
    return any([shp.is_box(), shp.is_polygon(), shp.is_path()])


def _index_layer_boxes(
    top: db.Cell,
    li: int,
) -> Dict[Tuple[int, int], List[Tuple[int, int, int, int]]]:
    """Index all metal shapes on layer li into a 2 um spatial hash grid."""
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]] = collections.defaultdict(list)
    it = top.begin_shapes_rec(li)
    while not it.at_end():
        shp = it.shape()
        if _is_areal_shape(shp):
            b = shp.bbox().transformed(it.trans())
            _add_rect_to_grid(grid, (b.left, b.bottom, b.right, b.top))
        it.next()
    return grid


def _apply_layer_patches(
    shps: db.Shapes,
    small: List[db.Polygon],
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    pref: str,
) -> Tuple[int, int]:
    """Insert DRC-safe patch rectangles into shps and update spatial grid."""
    patched = 0
    unpatched = 0
    for poly in small:
        bb = poly.bbox()
        res = _find_minarea_patch((bb.left, bb.bottom, bb.right, bb.top), grid, pref)
        if not res:
            unpatched += 1
            continue
        for rect in res:
            shps.insert(db.Box(*rect))
            _add_rect_to_grid(grid, rect)
        patched += 1
    return patched, unpatched


def _collect_small_outside_sram(reg_all: db.Region, sram_bbs: List[db.Box]) -> List[db.Polygon]:
    """Collect merged metal polygons below MIN_AREA_DBU2 outside all SRAMs."""
    small: List[db.Polygon] = []
    for poly in reg_all.each():
        if poly.area() < MIN_AREA_DBU2:
            if not _inside_any_sram(poly.bbox(), sram_bbs):
                small.append(poly)
    return small


def _is_valid_subbar(cand: db.Box, preg: db.Region) -> bool:
    """Return True iff cand is >= 200 nm wide/tall and lies wholly inside preg."""
    return all([cand.width() >= 200, cand.height() >= 200, (db.Region(cand) - preg).is_empty()])


def _scan_x_subbars(xs: List[int], y0: int, y1: int, preg: db.Region) -> List[Tuple[int, int, int, int]]:
    """Collect valid horizontal sub-rectangles across x-coordinates for fixed (y0, y1)."""
    found: List[Tuple[int, int, int, int]] = []
    for a in range(len(xs)):
        for b in range(a + 1, len(xs)):
            cand = db.Box(xs[a], y0, xs[b], y1)
            if _is_valid_subbar(cand, preg):
                found.append((xs[a], y0, xs[b], y1))
    return found


def _extract_maximal_bars(poly: db.Polygon) -> List[Tuple[int, int, int, int]]:
    """Decompose an orthogonal T/L polygon into maximal interior track rectangles."""
    pts = list(poly.each_point_hull())
    xs = sorted({p.x for p in pts})
    ys = sorted({p.y for p in pts})
    preg = db.Region(poly)
    bars: List[Tuple[int, int, int, int]] = []
    for i in range(len(ys)):
        for j in range(i + 1, len(ys)):
            bars.extend(_scan_x_subbars(xs, ys[i], ys[j], preg))
    bars.sort(key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), reverse=True)
    if bars:
        return bars[:6]
    bb = poly.bbox()
    return [(bb.left, bb.bottom, bb.right, bb.top)]


def _make_grown_box(bar: Tuple[int, int, int, int], axis: str, s1: int, s2: int) -> db.Box:
    """Grow bar along axis by (+s1, -s2) on 5 nm manufacturing grid."""
    if axis == "H":
        return db.Box(*_snap5_rect((bar[0] - s2, bar[1], bar[2] + s1, bar[3])))
    return db.Box(*_snap5_rect((bar[0], bar[1] - s2, bar[2], bar[3] + s1)))


def _cand_clears_others(cand: db.Box, preg: db.Region, others: db.Region) -> bool:
    """Verify union reaches >= 0.145 um^2 with 0 Mn.a/Mn.b neighbor violations."""
    creg = db.Region(cand)
    u = (preg + creg).merged()
    return all([
        u.area() >= 145_000,
        (creg & others).is_empty(),
        u.width_check(200, False, db.Region.Euclidian).is_empty(),
        creg.separation_check(others, 210, False, db.Region.Euclidian).is_empty(),
    ])


def _try_bar_axis(
    bar: Tuple[int, int, int, int],
    axis: str,
    preg: db.Region,
    others: db.Region,
) -> Optional[db.Box]:
    """Search step pairs along one axis for a clean min-area sub-bar extension."""
    for s1 in SUBBAR_STEPS:
        for s2 in SUBBAR_STEPS:
            cand = _make_grown_box(bar, axis, s1, s2)
            if _cand_clears_others(cand, preg, others):
                return cand
    return None


def _fallback_subbar_box(poly: db.Polygon, reg: db.Region) -> Optional[db.Box]:
    """Find an exact region-verified sub-bar patch for T/L polygons missed by bbox pass."""
    preg = db.Region(poly)
    others = reg.overlapping(db.Region(poly.bbox().enlarged(1500, 1500))) - preg
    for bar in _extract_maximal_bars(poly):
        for axis in ("H", "V"):
            found = _try_bar_axis(bar, axis, preg, others)
            if found is not None:
                return found
    return None


def _fallback_minkowski_pocket(poly: db.Polygon, reg: db.Region) -> Optional[db.Region]:
    """Compute O(1) 2D/L free-space pocket obeying Mn.a>=0.20um and Euclidian Mn.b>=0.21um."""
    preg = db.Region(poly)
    win = poly.bbox().enlarged(1000, 1000)
    others = reg.overlapping(db.Region(win.enlarged(500, 500))) - preg
    free_reg = (db.Region(win) - others.sized(210)).interacting(preg)
    pocket = (free_reg.sized(-100).sized(100) + preg).merged()
    ok = all([
        pocket.area() >= 145_000,
        (pocket & others).is_empty(),
        pocket.width_check(200, False, db.Region.Euclidian).is_empty(),
        pocket.space_check(210, False, db.Region.Euclidian).is_empty(),
        pocket.separation_check(others, 210, False, db.Region.Euclidian).is_empty(),
    ])
    return pocket if ok else None


def _patch_remaining_t_bars(top: db.Cell, li: int, sram_bbs: List[db.Box]) -> Tuple[int, int]:
    """Second-pass exact sub-bar & 2D/L pocket min-area patcher for residual Mn.d pads."""
    reg = db.Region(top.begin_shapes_rec(li))
    reg.merge()
    rem = _collect_small_outside_sram(reg, sram_bbs)
    fixed = 0
    for poly in rem:
        cand = _fallback_subbar_box(poly, reg)
        if cand is not None:
            top.shapes(li).insert(cand)
            reg.insert(cand)
            reg.merge()
            fixed += 1
            continue
        pock = _fallback_minkowski_pocket(poly, reg)
        if pock is not None:
            for sp in pock.each():
                top.shapes(li).insert(sp)
            reg.insert(pock)
            reg.merge()
            fixed += 1
    reg_post = db.Region(top.begin_shapes_rec(li))
    reg_post.merge()
    left = len(_collect_small_outside_sram(reg_post, sram_bbs))
    return fixed, left


def _pad_open_score(
    poly: db.Polygon,
    grid: Dict[Tuple[int, int], List[Tuple[int, int, int, int]]],
    pref: str,
) -> int:
    """Return total clean primary-axis clearance so constrained pads patch first."""
    b = poly.bbox()
    pos, neg = _max_clean_span((b.left, b.bottom, b.right, b.top), grid, pref, 210)
    return pos + neg


def _patch_stacked_via_minarea(
    ly: db.Layout,
    top: db.Cell,
    sram_bbs: List[db.Box],
) -> Dict[str, Dict[str, int]]:
    """Patch Mn.d stacked-via min-area pads on Metal2-Metal5 outside SRAMs (2-pass)."""
    stats: Dict[str, Dict[str, int]] = {}
    for lname, lnum, ldt, pref in PATCH_LAYERS:
        li = ly.find_layer(lnum, ldt)
        if li < 0:
            continue
        reg_all = db.Region(top.begin_shapes_rec(li))
        reg_all.merge()
        small = _collect_small_outside_sram(reg_all, sram_bbs)
        grid = _index_layer_boxes(top, li)
        small.sort(key=lambda p: _pad_open_score(p, grid, pref))
        patched, _ = _apply_layer_patches(top.shapes(li), small, grid, pref)
        t_fixed, left = _patch_remaining_t_bars(top, li, sram_bbs)
        stats[lname] = {"small": len(small), "patched": patched + t_fixed, "unpatched": left}
    return stats


def _snap_top_routing_to_5nm(ly: db.Layout, top: db.Cell) -> None:
    """Snap top-cell DEF routing boxes on Metal1-Metal5 to the 5 nm SG13G2 grid."""
    for _, lnum, ldt in CANONICAL_SG13G2_LAYERS:
        if lnum not in (8, 10, 30, 50, 67):
            continue
        li = ly.find_layer(lnum, ldt)
        if li >= 0:
            _snap_shapes_on_layer(top.shapes(li))


def _collect_offgrid_boxes(shps: db.Shapes) -> Tuple[List[db.Shape], List[db.Box]]:
    """Find top-cell Box shapes whose coordinates are not multiples of 5 nm."""
    to_erase: List[db.Shape] = []
    new_boxes: List[db.Box] = []
    for shp in shps.each():
        if shp.is_box():
            b = shp.box
            sr = _snap5_rect((b.left, b.bottom, b.right, b.top))
            if sr != (b.left, b.bottom, b.right, b.top):
                to_erase.append(shp)
                new_boxes.append(db.Box(*sr))
    return to_erase, new_boxes


def _snap_shapes_on_layer(shps: db.Shapes) -> None:
    """Replace any off-grid top-cell Box shapes on one layer with 5 nm-snapped Boxes."""
    to_erase, new_boxes = _collect_offgrid_boxes(shps)
    for shp in to_erase:
        shps.erase(shp)
    for nb in new_boxes:
        shps.insert(nb)


def _inside_sram_core(box: db.Box, sram_bbs: List[db.Box]) -> bool:
    """Return True iff box lies inside an SRAM bbox above its 480 nm south pin strip."""
    for sb in sram_bbs:
        if box.inside(sb) and box.bottom > sb.bottom + 480:
            return True
    return False


def _is_closable_notch(reg: db.Region, u: db.Box, sram_bbs: List[db.Box]) -> bool:
    """Check whether 5 nm-snapped bbox u closes a same-wire notch/corner with >= 210 nm neighbor clearance."""
    if _inside_sram_core(u, sram_bbs):
        return False
    if not all([min(u.width(), u.height()) <= 260, max(u.width(), u.height()) <= 450]):
        return False
    inter = reg.interacting(db.Region(u))
    if inter.count() != 1 or inter.area() < MIN_AREA_DBU2:
        return False
    others = reg.overlapping(db.Region(u.enlarged(500, 500))) - inter
    return db.Region(u).separation_check(others, 210, False, db.Region.Euclidian).is_empty()


def _expand_to_min200(b: db.Box) -> db.Box:
    """Expand a small same-wire corner/notch bbox to >= 200 nm on both axes on 5 nm grid."""
    cx = (b.left + b.right) // 2
    cy = (b.bottom + b.top) // 2
    x0 = min(b.left, cx - 100)
    x1 = max(b.right, x0 + 200)
    y0 = min(b.bottom, cy - 100)
    y1 = max(b.top, y0 + 200)
    return db.Box(*_snap5_rect((x0, y0, x1, y1)))


def _close_pairs_on_layer(top: db.Cell, li: int, reg: db.Region, pairs: db.EdgePairs, sram_bbs: List[db.Box], min200: bool) -> int:
    """Insert 5 nm-snapped corner/notch fill boxes for one EdgePairs check."""
    closed = 0
    for pair in pairs.each():
        raw_u = pair.first.bbox() + pair.second.bbox()
        u = _expand_to_min200(raw_u) if min200 else db.Box(*_snap5_rect((raw_u.left, raw_u.bottom, raw_u.right, raw_u.top)))
        if _is_closable_notch(reg, u, sram_bbs):
            top.shapes(li).insert(u)
            closed += 1
    return closed


def _close_layer_notches(top: db.Cell, li: int, sram_bbs: List[db.Box]) -> int:
    """Close same-polygon wire self-notches (Mn.b) and corner jogs (Mn.a) on 5 nm grid."""
    reg = db.Region(top.begin_shapes_rec(li))
    reg.merge()
    c1 = _close_pairs_on_layer(top, li, reg, reg.space_check(210, False, db.Region.Euclidian), sram_bbs, False)
    reg2 = db.Region(top.begin_shapes_rec(li))
    reg2.merge()
    c2 = _close_pairs_on_layer(top, li, reg2, reg2.width_check(200, False, db.Region.Euclidian), sram_bbs, True)
    return c1 + c2


def _close_same_wire_notches(ly: db.Layout, top: db.Cell, sram_bbs: List[db.Box]) -> int:
    """Close <= 30 nm same-polygon Metal2-Metal5 self-notches outside SRAMs."""
    total = 0
    for _, lnum, ldt, _ in PATCH_LAYERS:
        li = ly.find_layer(lnum, ldt)
        if li >= 0:
            total += _close_layer_notches(top, li, sram_bbs)
    return total


def _is_cell_ghost_or_empty_child(cell: db.Cell, direct_children: set[int]) -> bool:
    """Return True iff cell is a KLayout ghost cell or an empty instantiated macro/stdcell."""
    if cell.is_ghost_cell():
        return True
    if cell.cell_index() in direct_children:
        return cell.dbbox().empty()
    return False


def _collect_ghost_cells(ly: db.Layout, top: db.Cell) -> List[str]:
    """Identify all unmerged ghost cells or empty instantiated stdcell/SRAM cells."""
    direct_children = set(top.each_child_cell())
    ghosts: List[str] = []
    for cell in ly.each_cell():
        if _is_cell_ghost_or_empty_child(cell, direct_children):
            ghosts.append(cell.name)
    return sorted(ghosts)


def _count_all_layers(ly: db.Layout, top: db.Cell) -> Dict[str, int]:
    """Count recursive shapes per GDS layer/datatype across top cell."""
    counts: Dict[str, int] = {}
    for li in ly.layer_indices():
        info = ly.get_info(li)
        cnt = db.Region(top.begin_shapes_rec(li)).count()
        if cnt > 0:
            key = f"{info.layer}/{info.datatype}"
            counts[key] = counts.get(key, 0) + int(cnt)
    return counts


def audit_gds_layout(gds_path: pathlib.Path) -> Dict[str, object]:
    """Inspect a GDSII file for real SG13G2 FEOL/BEOL layers, 0 ghost cells, and 0 TM1/2."""
    raw = gds_path.read_bytes()
    ly = db.Layout()
    ly.read(str(gds_path))
    top = ly.top_cell()
    bb = top.dbbox()
    all_layers = _count_all_layers(ly, top)
    canon = {name: int(all_layers.get(f"{ln}/{dt}", 0)) for name, ln, dt in CANONICAL_SG13G2_LAYERS}
    ghosts = _collect_ghost_cells(ly, top)
    feol_ok = min(canon["Activ_1_0"], canon["GatPoly_5_0"], canon["Cont_6_0"]) > 0
    beol_ok = min(
        canon["Metal1_8_0"], canon["Metal2_10_0"], canon["Metal3_30_0"],
        canon["Metal4_50_0"], canon["Metal5_67_0"],
    ) > 0
    tm_ok = all([canon["TopMetal1_126_0"] == 0, canon["TopMetal2_134_0"] == 0])
    ghost_ok = len(ghosts) == 0
    return {
        "gds_path": str(gds_path),
        "gds_sha256": hashlib.sha256(raw).hexdigest(),
        "gds_size_bytes": len(raw),
        "top_cell": top.name,
        "cell_count_in_gds": ly.cells(),
        "bbox_um": [round(bb.left, 3), round(bb.bottom, 3), round(bb.right, 3), round(bb.top, 3)],
        "ghost_cell_count": len(ghosts),
        "ghost_cells": ghosts[:25],
        "canonical_layers": canon,
        "all_nonempty_layers": all_layers,
        "feol_present": feol_ok,
        "beol_m1_m5_present": beol_ok,
        "topmetal_126_134_zero": tm_ok,
        "passed": all([feol_ok, beol_ok, tm_ok, ghost_ok]),
    }


def _try_insert_nwell_fill(top: db.Cell, li_nw: int, act_reg: db.Region, cand: db.Box) -> int:
    """Insert NWell step fill box if completely free of Activ shapes."""
    if (db.Region(cand) & act_reg).is_empty():
        top.shapes(li_nw).insert(cand)
        return 2
    return 0


def _find_spanning_nwell(nw_reg: db.Region, sb: db.Box) -> Optional[db.Polygon]:
    """Return the lowest merged NWell polygon spanning continuously across [sb.left, sb.right]."""
    best: Optional[db.Polygon] = None
    for poly in nw_reg.each():
        b = poly.bbox()
        if b.left <= sb.left and b.right >= sb.right:
            if best is None or b.bottom < best.bbox().bottom:
                best = poly
    return best


def _bridge_north_halo_nwell(top: db.Cell, li_nw: int, li_act: int, sb: db.Box) -> int:
    """Level cut_rows NWell bottom step on the first uncut row above a North SRAM halo."""
    band = db.Box(sb.left - 30000, sb.top + 1000, sb.right + 30000, sb.top + 32000)
    nw_reg = db.Region(top.begin_shapes_rec_touching(li_nw, band)) & db.Region(band)
    nw_reg.merge()
    span_poly = _find_spanning_nwell(nw_reg, sb)
    if span_poly is None:
        return 0
    act_reg = db.Region(top.begin_shapes_rec_touching(li_act, band))
    y0 = span_poly.bbox().bottom
    strip = db.Region(db.Box(sb.left - 26000, y0, sb.right + 26000, y0 + 1800)) - db.Region(span_poly)
    closed = 0
    for poly in strip.each():
        pb = poly.bbox()
        if pb.width() >= sb.width() and pb.height() <= 1800:
            cand = db.Box(*_snap5_rect((pb.left, pb.bottom, pb.right, pb.top + 200)))
            closed += _try_insert_nwell_fill(top, li_nw, act_reg, cand)
    return closed


def _close_sram_halo_nwell_steps(ly: db.Layout, top: db.Cell, sram_bbs: List[db.Box]) -> int:
    """Close cut_rows NWell step corners on SRAM halos when Activ-free."""
    li_nw, li_act = ly.find_layer(31, 0), ly.find_layer(1, 0)
    if min(li_nw, li_act) < 0:
        return 0
    closed = 0
    for sb in sram_bbs:
        closed += _bridge_north_halo_nwell(top, li_nw, li_act, sb)
    return closed


def merge_and_audit_macro_gds(
    def_path: pathlib.Path,
    sram_type: str,
    gds_out: pathlib.Path,
) -> Dict[str, object]:
    """Merge routed macro DEF with real transistor GDSII (no CMP fill) and audit layers."""
    ly = _merge_def_real_silicon(def_path, sram_type)
    top = ly.top_cell()
    _snap_top_routing_to_5nm(ly, top)
    sram_bbs = _find_sram_bboxes(ly, top)
    nw_closed = _close_sram_halo_nwell_steps(ly, top, sram_bbs)
    patch_stats = _patch_stacked_via_minarea(ly, top, sram_bbs)
    notches_closed = _close_same_wire_notches(ly, top, sram_bbs)
    gds_out.parent.mkdir(parents=True, exist_ok=True)
    ly.write(str(gds_out))
    audit = audit_gds_layout(gds_out)
    audit["macro_resolution_mode"] = 0
    audit["cmp_dummy_fill_applied"] = False
    audit["minarea_patch_stats"] = patch_stats
    audit["same_wire_notches_closed"] = notches_closed
    audit["sram_halo_nwell_steps_closed"] = nw_closed
    return audit


def _execute_cli_mode(args: argparse.Namespace) -> Dict[str, object]:
    """Dispatch CLI arguments to standalone GDS audit or full DEF->GDS merge."""
    if args.audit_only_gds:
        return audit_gds_layout(pathlib.Path(args.audit_only_gds))
    if not all([args.def_in, args.sram_type, args.gds_out]):
        raise SystemExit("--def-in, --sram-type, and --gds-out required unless --audit-only-gds set")
    return merge_and_audit_macro_gds(
        pathlib.Path(args.def_in),
        args.sram_type,
        pathlib.Path(args.gds_out),
    )


def main() -> int:
    """CLI entry point for real SG13G2 macro GDSII merge or standalone GDS layer audit."""
    ap = argparse.ArgumentParser(description="V6.0-JEDI Real SG13G2 DEF->GDSII Merge & Layer Audit")
    ap.add_argument("--def-in", default="")
    ap.add_argument("--sram-type", default="")
    ap.add_argument("--gds-out", default="")
    ap.add_argument("--audit-only-gds", default="")
    ap.add_argument("--audit-json-out", required=True)
    args = ap.parse_args()
    res = _execute_cli_mode(args)
    out_p = pathlib.Path(args.audit_json_out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"gds_path": res["gds_path"], "passed": res["passed"], "ghost_cell_count": res["ghost_cell_count"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
