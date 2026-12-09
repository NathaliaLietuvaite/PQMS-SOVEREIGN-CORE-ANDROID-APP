#!/usr/bin/env python3
"""
rtl_v7_falcon/scripts/v7_38a_def2gds_finisher.py

PQMS / V-MAX-12 (FALCON V7.0.1 / SYNC-38 Gate 38A — Spine Mode B @ 100.0 MHz):
Isolated V7 SG13G2 DEF -> GDSII Stream Merge & Boxed-Via Min-Area Finisher.
Wraps unmodified rtl_v6.scripts.v6_def2gds_merge and closes residual Metal3
stacked-via pads boxed inside 760 nm U-bridges via DRC-verified jog/via slides.

Executed under /home/nathalia/.local/signoff_env/bin/python3 (klayout.db).
OP02-AST-clean: 0 semicolons, 0 tabs, flat functions (max McCabe CC <= 5).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Dict, List, Optional, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import klayout.db as db

from rtl_v6.scripts.v6_def2gds_merge import (
    _close_same_wire_notches,
    _close_sram_halo_nwell_steps,
    _collect_small_outside_sram,
    _find_sram_bboxes,
    _inside_any_sram,
    _inside_sram_core,
    _is_areal_shape,
    _merge_def_real_silicon,
    _patch_stacked_via_minarea,
    _snap5_rect,
    _snap_top_routing_to_5nm,
    audit_gds_layout,
)

JOG_DIRS: Tuple[Tuple[int, int], ...] = ((1, 1), (1, -1), (-1, 1), (-1, -1))
VIA_SLIDES: Tuple[Tuple[int, int], ...] = (
    (0, -420), (25, -420), (-25, -420), (30, -420), (-30, -420),
    (0, 420), (25, 420), (-25, 420), (30, 420), (-30, 420),
    (0, -840), (25, -840), (-25, -840), (30, -840), (-30, -840),
    (0, 840), (25, 840), (-25, 840), (30, 840), (-30, 840),
    (0, -1260), (25, -1260), (-25, -1260),
    (0, 1260), (25, 1260), (-25, 1260),
)
LEFT_EXTS: Tuple[int, ...] = (50, 100, 150, 255, 360, 460)
M1_STEPS: Tuple[int, ...] = (60, 100, 140, 180, 240, 320, 420)


def _m1_cand_clean(cand: db.Box, preg: db.Region, others: db.Region) -> bool:
    """Verify Metal1 min-area candidate reaches >= 0.092 um^2 with M1.a>=160 and M1.b>=180."""
    creg = db.Region(cand)
    u = (preg + creg).merged()
    return all([
        u.area() >= 92_000,
        (creg & others).is_empty(),
        u.width_check(160, False, db.Region.Euclidian).is_empty(),
        u.space_check(180, False, db.Region.Euclidian).is_empty(),
        creg.separation_check(others, 180, False, db.Region.Euclidian).is_empty(),
    ])


def _find_m1_pad_box(bb: db.Box, preg: db.Region, others: db.Region) -> Optional[db.Box]:
    """Search H/V extensions on 5 nm grid for an isolated < 0.090 um^2 Metal1 Via1 pad."""
    for s1 in (0, *M1_STEPS):
        for s2 in M1_STEPS:
            for cand in (
                db.Box(bb.left - s1, bb.bottom, bb.right + s2, bb.top),
                db.Box(bb.left - s2, bb.bottom, bb.right + s1, bb.top),
                db.Box(bb.left, bb.bottom - s1, bb.right, bb.top + s2),
                db.Box(bb.left, bb.bottom - s2, bb.right, bb.top + s1),
            ):
                if _m1_cand_clean(cand, preg, others):
                    return cand
    return None


def _patch_one_m1_poly(top: db.Cell, li_m1: int, poly: db.Polygon) -> bool:
    """Patch one isolated < 0.090 um^2 Metal1 polygon outside SRAM if DRC-clean."""
    bb = poly.bbox()
    win = bb.enlarged(1200, 1200)
    loc = (db.Region(top.begin_shapes_rec_touching(li_m1, win)) & db.Region(win)).merged()
    preg = db.Region(poly)
    cand = _find_m1_pad_box(bb, preg, loc - preg)
    if cand is None:
        return False
    top.shapes(li_m1).insert(cand)
    return True


def _collect_small_m1_outside_sram(reg: db.Region, sram_bbs: List[db.Box]) -> List[db.Polygon]:
    """Collect merged Metal1 polygons below 0.090 um^2 outside all SRAM macros."""
    small: List[db.Polygon] = []
    for poly in reg.each():
        if poly.area() < 90_000:
            if not _inside_any_sram(poly.bbox(), sram_bbs):
                small.append(poly)
    return small


def _finish_m1_minarea_pads(
    ly: db.Layout,
    top: db.Cell,
    sram_bbs: List[db.Box],
) -> Tuple[int, int]:
    """Patch any residual < 0.090 um^2 Metal1 Via1 pads outside SRAMs."""
    li_m1 = ly.find_layer(8, 0)
    if li_m1 < 0:
        return 0, 0
    reg = db.Region(top.begin_shapes_rec(li_m1))
    reg.merge()
    small = _collect_small_m1_outside_sram(reg, sram_bbs)
    fixed = 0
    for poly in small:
        if _patch_one_m1_poly(top, li_m1, poly):
            fixed += 1
    reg_post = db.Region(top.begin_shapes_rec(li_m1))
    reg_post.merge()
    left = len(_collect_small_m1_outside_sram(reg_post, sram_bbs))
    return fixed, left


def _expand_to_min160(b: db.Box) -> db.Box:
    """Expand a small Metal1 same-wire corner/notch bbox to >= 160 nm on 5 nm grid."""
    cx = (b.left + b.right) // 2
    cy = (b.bottom + b.top) // 2
    x0 = min(b.left, cx - 80)
    x1 = max(b.right, x0 + 160)
    y0 = min(b.bottom, cy - 80)
    y1 = max(b.top, y0 + 160)
    return db.Box(*_snap5_rect((x0, y0, x1, y1)))


def _is_closable_m1_notch(reg: db.Region, u: db.Box, sram_bbs: List[db.Box]) -> bool:
    """Verify 5 nm-snapped bbox u closes a same-wire Metal1 notch with >= 180 nm neighbor clearance."""
    if _inside_sram_core(u, sram_bbs):
        return False
    if not all([min(u.width(), u.height()) <= 240, max(u.width(), u.height()) <= 420]):
        return False
    inter = reg.interacting(db.Region(u))
    if not all([inter.count() == 1, inter.area() >= 90_000]):
        return False
    merged_self = (inter + db.Region(u)).merged()
    others = reg.overlapping(db.Region(u.enlarged(450, 450))) - inter
    return all([
        merged_self.width_check(160, False, db.Region.Euclidian).is_empty(),
        merged_self.space_check(180, False, db.Region.Euclidian).is_empty(),
        db.Region(u).separation_check(others, 180, False, db.Region.Euclidian).is_empty(),
    ])


def _m1_notch_candidates(b: db.Box) -> Tuple[db.Box, ...]:
    """Generate raw, center-expanded, and edge-flush >= 160 nm boxes on 5 nm grid."""
    return (
        db.Box(*_snap5_rect((b.left, b.bottom, b.right, b.top))),
        _expand_to_min160(b),
        db.Box(*_snap5_rect((b.left - 40, b.bottom, max(b.right + 80, b.left + 160), max(b.top, b.bottom + 160)))),
        db.Box(*_snap5_rect((min(b.left - 80, b.right - 160), b.bottom, b.right + 40, max(b.top, b.bottom + 160)))),
        db.Box(*_snap5_rect((b.left - 40, min(b.bottom, b.top - 160), max(b.right + 80, b.left + 160), b.top + 25))),
    )


def _try_close_one_m1_pair(
    top: db.Cell,
    li_m1: int,
    reg: db.Region,
    raw_b: db.Box,
    sram_bbs: List[db.Box],
) -> int:
    """Try candidate boxes for one Metal1 self-notch/neck edge-pair and insert first clean match."""
    for u in _m1_notch_candidates(raw_b):
        if _is_closable_m1_notch(reg, u, sram_bbs):
            top.shapes(li_m1).insert(u)
            return 1
    return 0


def _close_m1_pairs(
    top: db.Cell,
    li_m1: int,
    reg: db.Region,
    pairs: db.EdgePairs,
    focus: db.Box,
    sram_bbs: List[db.Box],
) -> int:
    """Insert 5 nm-snapped corner/notch fill boxes for Metal1 pairs overlapping focus."""
    closed = 0
    for pair in pairs.each():
        raw_b = pair.first.bbox() + pair.second.bbox()
        if raw_b.overlaps(focus):
            closed += _try_close_one_m1_pair(top, li_m1, reg, raw_b, sram_bbs)
    return closed


def _close_m1_in_local_win(
    top: db.Cell,
    li_m1: int,
    tbb: db.Box,
    sram_bbs: List[db.Box],
) -> int:
    """Close same-wire Metal1 self-notches (< 180 nm) and necks (< 160 nm) around tbb."""
    focus = tbb.enlarged(100, 100)
    win = tbb.enlarged(800, 800)
    reg1 = (db.Region(top.begin_shapes_rec_touching(li_m1, win)) & db.Region(win)).merged()
    c1 = _close_m1_pairs(top, li_m1, reg1, reg1.space_check(180, False, db.Region.Euclidian), focus, sram_bbs)
    reg2 = (db.Region(top.begin_shapes_rec_touching(li_m1, win)) & db.Region(win)).merged()
    c2 = _close_m1_pairs(top, li_m1, reg2, reg2.width_check(160, False, db.Region.Euclidian), focus, sram_bbs)
    return c1 + c2


def _close_m1_same_wire_notches(ly: db.Layout, top: db.Cell, sram_bbs: List[db.Box]) -> int:
    """Scan only top-cell routed Metal1 signal segments (O(1) local windows) to close notches."""
    li_m1 = ly.find_layer(8, 0)
    if li_m1 < 0:
        return 0
    top_m1 = db.Region(top.shapes(li_m1))
    top_m1.merge()
    closed = 0
    for tp in top_m1.each():
        tbb = tp.bbox()
        if all([max(tbb.width(), tbb.height()) <= 25_000, not _inside_sram_core(tbb, sram_bbs)]):
            closed += _close_m1_in_local_win(top, li_m1, tbb, sram_bbs)
    return closed


def _collect_trimmed_shapes(
    shps: db.Shapes,
    cut_box: db.Box,
) -> Tuple[List[db.Shape], List[db.Polygon]]:
    """Collect top-cell shapes touching cut_box and their boolean difference polygons."""
    to_erase: List[db.Shape] = []
    repl_polys: List[db.Polygon] = []
    creg = db.Region(cut_box)
    for shp in shps.each_touching(cut_box):
        if _is_areal_shape(shp):
            to_erase.append(shp)
            repl_polys.extend(list((db.Region(shp.polygon) - creg).each()))
    return to_erase, repl_polys


def _subtract_box_on_top_layer(shps: db.Shapes, cut_box: db.Box) -> None:
    """Boolean-subtract cut_box from areal top-cell shapes on one layer."""
    to_erase, repl_polys = _collect_trimmed_shapes(shps, cut_box)
    for shp in to_erase:
        shps.erase(shp)
    for dp in repl_polys:
        shps.insert(dp)


def _record_via_inst_if_single(
    ly: db.Layout,
    it: db.RecursiveShapeIterator,
    pad_lim: db.Box,
    seen: Dict[Tuple[int, int, int], db.Instance],
) -> None:
    """Store single-placement VIA_* cell instance if shape lies inside pad_lim."""
    sbb = it.shape().bbox().transformed(it.trans())
    if not all([sbb.inside(pad_lim), len(it.path()) == 1]):
        return
    inst = it.path()[0].inst()
    cname = ly.cell_name(inst.cell_index)
    if all([cname.startswith("VIA_"), inst.size() == 1]):
        seen[(inst.cell_index, inst.bbox().left, inst.bbox().bottom)] = inst


def _find_single_via_insts(
    ly: db.Layout,
    top: db.Cell,
    li_m3: int,
    target: db.Box,
) -> List[db.Instance]:
    """Locate single-placement VIA_* instances overlapping target on Metal3."""
    seen: Dict[Tuple[int, int, int], db.Instance] = {}
    pad_lim = target.enlarged(10, 10)
    it = top.begin_shapes_rec_touching(li_m3, target)
    while not it.at_end():
        _record_via_inst_if_single(ly, it, pad_lim, seen)
        it.next()
    return list(seen.values())


def _build_right_jog_geom(
    bb: db.Box,
    lx0: int,
    y0_tr: int,
    y1_tr: int,
    det_y0: int,
    det_y1: int,
    vdir: int,
) -> Tuple[db.Box, db.Box, db.Box, db.Box, db.Box, db.Box, db.Box]:
    """Construct probe/cut/add/pad boxes for a +420 nm right U-bridge leg slide."""
    shift = 420
    cut_y0, cut_y1 = (y0_tr, det_y0) if vdir > 0 else (det_y1, y1_tr)
    leg_y0, leg_y1 = min(y0_tr, det_y0), max(y1_tr, det_y1)
    return (
        db.Box(lx0 + 5, y0_tr + 5, lx0 + 195, y1_tr - 5),
        db.Box(lx0, det_y0, lx0 + 200, det_y1),
        db.Box(lx0 + shift, y0_tr, lx0 + shift + 200, y1_tr),
        db.Box(lx0, cut_y0, lx0 + shift, cut_y1),
        db.Box(lx0, det_y0, lx0 + shift + 200, det_y1),
        db.Box(lx0 + shift, leg_y0, lx0 + shift + 200, leg_y1),
        db.Box(bb.left, bb.bottom, bb.left + 700, bb.top),
    )


def _build_left_jog_geom(
    bb: db.Box,
    rx1: int,
    y0_tr: int,
    y1_tr: int,
    det_y0: int,
    det_y1: int,
    vdir: int,
) -> Tuple[db.Box, db.Box, db.Box, db.Box, db.Box, db.Box, db.Box]:
    """Construct probe/cut/add/pad boxes for a -420 nm left U-bridge leg slide."""
    shift = 420
    cut_y0, cut_y1 = (y0_tr, det_y0) if vdir > 0 else (det_y1, y1_tr)
    leg_y0, leg_y1 = min(y0_tr, det_y0), max(y1_tr, det_y1)
    return (
        db.Box(rx1 - 195, y0_tr + 5, rx1 - 5, y1_tr - 5),
        db.Box(rx1 - 200, det_y0, rx1, det_y1),
        db.Box(rx1 - shift - 200, y0_tr, rx1 - shift, y1_tr),
        db.Box(rx1 - shift, cut_y0, rx1, cut_y1),
        db.Box(rx1 - shift - 200, det_y0, rx1, det_y1),
        db.Box(rx1 - shift - 200, leg_y0, rx1 - shift, leg_y1),
        db.Box(bb.right - 700, bb.bottom, bb.right, bb.top),
    )


def _select_jog_geom(
    bb: db.Box,
    others: db.Region,
    side: int,
    vdir: int,
) -> Optional[Tuple[db.Box, db.Box, db.Box, db.Box, db.Box, db.Box, db.Box]]:
    """Locate neighbor jog leg on side (+1/-1) and build candidate slide boxes."""
    y0_tr = (((bb.bottom + bb.top) // 2 - 100 + 2) // 5) * 5
    y1_tr = y0_tr + 200
    probe = db.Box(bb.right, y0_tr, bb.right + 350, y1_tr) if side > 0 else db.Box(bb.left - 350, y0_tr, bb.left, y1_tr)
    hit = others & db.Region(probe)
    if hit.is_empty():
        return None
    det_y0 = y0_tr + 420 if vdir > 0 else y0_tr - 420
    if side > 0:
        return _build_right_jog_geom(bb, hit.bbox().left, y0_tr, y1_tr, det_y0, det_y0 + 200, vdir)
    return _build_left_jog_geom(bb, hit.bbox().right, y0_tr, y1_tr, det_y0, det_y0 + 200, vdir)


def _jog_slide_drc_ok(
    poly: db.Polygon,
    others: db.Region,
    vias: db.Region,
    geom: Tuple[db.Box, db.Box, db.Box, db.Box, db.Box, db.Box, db.Box],
) -> bool:
    """Verify U-bridge leg slide preserves single-net topology, vias, Mn.a, Mn.b, and Mn.d."""
    n_probe, det_chk, arm_chk, cut_box, add_b1, add_b2, p_box = geom
    n_reg = others.interacting(db.Region(n_probe))
    rest = others - n_reg
    pre_ok = all([
        n_reg.count() == 1,
        (db.Region(det_chk) - n_reg).is_empty(),
        (db.Region(arm_chk) - n_reg).is_empty(),
        ((db.Region(cut_box) + db.Region(add_b2.enlarged(50, 50))) & vias).is_empty(),
        (db.Region(cut_box) & rest).is_empty(),
    ])
    if not pre_ok:
        return False
    n_new = (n_reg - db.Region(cut_box) + db.Region(add_b1) + db.Region(add_b2)).merged()
    p_new = (db.Region(poly) + db.Region(p_box)).merged()
    return all([
        n_new.count() == 1,
        n_new.area() >= 145_000,
        p_new.count() == 1,
        p_new.area() >= 145_000,
        (n_new & rest).is_empty(),
        (p_new & (rest + n_new)).is_empty(),
        n_new.width_check(200, False, db.Region.Euclidian).is_empty(),
        n_new.space_check(210, False, db.Region.Euclidian).is_empty(),
        n_new.separation_check(rest, 210, False, db.Region.Euclidian).is_empty(),
        p_new.width_check(200, False, db.Region.Euclidian).is_empty(),
        p_new.separation_check(rest + n_new, 210, False, db.Region.Euclidian).is_empty(),
    ])


def _try_jog_leg_slide(
    top: db.Cell,
    li_m3: int,
    li_v2: int,
    li_v3: int,
    poly: db.Polygon,
) -> bool:
    """Attempt Pass-A U-bridge / Z-jog vertical leg slide across 4 directions."""
    bb = poly.bbox()
    win = bb.enlarged(2500, 1800)
    loc_m3 = (db.Region(top.begin_shapes_rec_touching(li_m3, win)) & db.Region(win)).merged()
    loc_vias = (
        db.Region(top.begin_shapes_rec_touching(li_v2, win))
        + db.Region(top.begin_shapes_rec_touching(li_v3, win))
    ) & db.Region(win)
    others = loc_m3 - db.Region(poly)
    for side, vdir in JOG_DIRS:
        geom = _select_jog_geom(bb, others, side, vdir)
        if geom is not None:
            if _jog_slide_drc_ok(poly, others, loc_vias, geom):
                shps = top.shapes(li_m3)
                _subtract_box_on_top_layer(shps, geom[3])
                shps.insert(geom[4])
                shps.insert(geom[5])
                shps.insert(geom[6])
                return True
    return False


def _bridge_and_vias_clean(
    v_bb: db.Box,
    v_new: db.Box,
    ctx: Dict[str, db.Region],
) -> Optional[db.Box]:
    """Verify shifted Via2/Via3 spacing >= 220 nm and M2/M4 bridge clearance >= 240 nm."""
    br_box = db.Box(
        min(v_bb.left, v_new.left) - 5,
        min(v_bb.bottom, v_new.bottom) - 50,
        max(v_bb.right, v_new.right) + 5,
        max(v_bb.top, v_new.top) + 50,
    )
    m2_u = (ctx["m2_self"] + db.Region(br_box)).merged()
    m4_u = (ctx["m4_self"] + db.Region(br_box)).merged()
    ok = all([
        db.Region(v_new).separation_check(ctx["v2_oth"], 220, False, db.Region.Euclidian).is_empty(),
        db.Region(v_new).separation_check(ctx["v3_oth"], 220, False, db.Region.Euclidian).is_empty(),
        (db.Region(br_box) & ctx["m2_oth"]).is_empty(),
        (db.Region(br_box) & ctx["m4_oth"]).is_empty(),
        m2_u.width_check(200, False, db.Region.Euclidian).is_empty(),
        m2_u.space_check(210, False, db.Region.Euclidian).is_empty(),
        m2_u.separation_check(ctx["m2_oth"], 240, False, db.Region.Euclidian).is_empty(),
        m4_u.width_check(200, False, db.Region.Euclidian).is_empty(),
        m4_u.space_check(210, False, db.Region.Euclidian).is_empty(),
        m4_u.separation_check(ctx["m4_oth"], 240, False, db.Region.Euclidian).is_empty(),
    ])
    return br_box if ok else None


def _find_shifted_m3_pad(v_new: db.Box, m3_oth: db.Region) -> Optional[db.Box]:
    """Find a 700x210 nm Metal3 pad with >= 50 nm E/W endcaps (M3.c1/V3.c1) and >= 210 nm spacing."""
    for left_ext in LEFT_EXTS:
        right_ext = 510 - left_ext
        m3_cand = db.Box(v_new.left - left_ext, v_new.bottom - 10, v_new.right + right_ext, v_new.top + 10)
        m3_reg = db.Region(m3_cand)
        ok = all([
            right_ext >= 50,
            m3_reg.area() >= 145_000,
            (m3_reg & m3_oth).is_empty(),
            m3_reg.width_check(200, False, db.Region.Euclidian).is_empty(),
            m3_reg.separation_check(m3_oth, 210, False, db.Region.Euclidian).is_empty(),
        ])
        if ok:
            return m3_cand
    return None


def _build_stacked_via_ctx(
    ly: db.Layout,
    top: db.Cell,
    poly: db.Polygon,
) -> Optional[Tuple[db.Box, List[db.Instance], Dict[str, db.Region]]]:
    """Extract local M2/V2/M3/V3/M4 regions for a single stacked Via2+Via3 pad."""
    bb = poly.bbox()
    li_m3 = ly.find_layer(30, 0)
    via_insts = _find_single_via_insts(ly, top, li_m3, bb)
    if len(via_insts) != 2:
        return None
    win = bb.enlarged(2600, 2200)
    preg = db.Region(poly)
    r_v2 = db.Region(top.begin_shapes_rec_touching(ly.find_layer(29, 0), win)) & db.Region(win)
    r_v3 = db.Region(top.begin_shapes_rec_touching(ly.find_layer(49, 0), win)) & db.Region(win)
    v2_in, v3_in = r_v2 & preg, r_v3 & preg
    if not all([v2_in.count() == 1, v3_in.count() == 1, v2_in.bbox() == v3_in.bbox()]):
        return None
    v_bb = v2_in.bbox()
    r_m2 = (db.Region(top.begin_shapes_rec_touching(ly.find_layer(10, 0), win)) & db.Region(win)).merged()
    r_m3 = (db.Region(top.begin_shapes_rec_touching(li_m3, win)) & db.Region(win)).merged()
    r_m4 = (db.Region(top.begin_shapes_rec_touching(ly.find_layer(50, 0), win)) & db.Region(win)).merged()
    m2_self, m4_self = r_m2.interacting(db.Region(v_bb)), r_m4.interacting(db.Region(v_bb))
    if not all([m2_self.count() == 1, m4_self.count() == 1]):
        return None
    ctx = {
        "m2_self": m2_self,
        "m4_self": m4_self,
        "m2_oth": r_m2 - m2_self,
        "m3_oth": r_m3 - preg,
        "m4_oth": r_m4 - m4_self,
        "v2_oth": r_v2 - v2_in,
        "v3_oth": r_v3 - v3_in,
    }
    return v_bb, via_insts, ctx


def _commit_stacked_via_slide(
    ly: db.Layout,
    top: db.Cell,
    old_bb: db.Box,
    via_insts: List[db.Instance],
    br_box: db.Box,
    v_new: db.Box,
    m3_cand: db.Box,
) -> None:
    """Dissolve boxed VIA_* pair and insert shifted DRC-clean M2/V2/M3/V3/M4 shapes."""
    _subtract_box_on_top_layer(top.shapes(ly.find_layer(30, 0)), old_bb)
    for vinst in via_insts:
        top.erase(vinst)
    top.shapes(ly.find_layer(10, 0)).insert(br_box)
    top.shapes(ly.find_layer(29, 0)).insert(v_new)
    top.shapes(ly.find_layer(30, 0)).insert(m3_cand)
    top.shapes(ly.find_layer(49, 0)).insert(v_new)
    top.shapes(ly.find_layer(50, 0)).insert(br_box)


def _eval_one_via_slide(
    v_bb: db.Box,
    dx: int,
    dy: int,
    ctx: Dict[str, db.Region],
) -> Optional[Tuple[db.Box, db.Box, db.Box]]:
    """Evaluate one (dx, dy) stacked-via candidate and return (br_box, v_new, m3_cand) if DRC-clean."""
    v_new = v_bb.moved(dx, dy)
    br_box = _bridge_and_vias_clean(v_bb, v_new, ctx)
    if br_box is None:
        return None
    m3_cand = _find_shifted_m3_pad(v_new, ctx["m3_oth"])
    if m3_cand is None:
        return None
    return br_box, v_new, m3_cand


def _try_slide_stacked_via(ly: db.Layout, top: db.Cell, poly: db.Polygon) -> bool:
    """Attempt Pass-B stacked Via2+Via3 vertical track slide into an open M3 track."""
    unpacked = _build_stacked_via_ctx(ly, top, poly)
    if unpacked is None:
        return False
    v_bb, via_insts, ctx = unpacked
    for dx, dy in VIA_SLIDES:
        hit = _eval_one_via_slide(v_bb, dx, dy, ctx)
        if hit is not None:
            _commit_stacked_via_slide(ly, top, poly.bbox(), via_insts, hit[0], hit[1], hit[2])
            return True
    return False


def _solve_one_boxed_m3_pad(
    ly: db.Layout,
    top: db.Cell,
    li_m3: int,
    li_v2: int,
    li_v3: int,
    poly: db.Polygon,
) -> bool:
    """Solve one boxed Metal3 pad via Pass-A jog leg slide or Pass-B stacked-via slide."""
    if _try_jog_leg_slide(top, li_m3, li_v2, li_v3, poly):
        return True
    return _try_slide_stacked_via(ly, top, poly)


def _finish_boxed_m3_pads(
    ly: db.Layout,
    top: db.Cell,
    sram_bbs: List[db.Box],
) -> Tuple[int, int]:
    """Close residual Metal3 min-area pads boxed inside U-bridges after V6 2-pass patcher."""
    li_m3 = ly.find_layer(30, 0)
    li_v2 = ly.find_layer(29, 0)
    li_v3 = ly.find_layer(49, 0)
    if li_m3 < 0:
        return 0, 0
    reg = db.Region(top.begin_shapes_rec(li_m3))
    reg.merge()
    rem = _collect_small_outside_sram(reg, sram_bbs)
    fixed = 0
    for poly in rem:
        if _solve_one_boxed_m3_pad(ly, top, li_m3, li_v2, li_v3, poly):
            fixed += 1
    reg_post = db.Region(top.begin_shapes_rec(li_m3))
    reg_post.merge()
    left = len(_collect_small_outside_sram(reg_post, sram_bbs))
    return fixed, left


def _insert_ew50_via2(top: db.Cell, cut: db.Box, s_ext: int, n_ext: int) -> None:
    """Insert explicit Via2 cut + 50 nm E/W Metal2/Metal3 endcaps with directional N/S Metal2."""
    ly = top.layout()
    top.shapes(ly.find_layer(29, 0)).insert(cut)
    top.shapes(ly.find_layer(30, 0)).insert(db.Box(cut.left - 50, cut.bottom - 5, cut.right + 50, cut.top + 5))
    top.shapes(ly.find_layer(10, 0)).insert(
        db.Box(cut.left - 50, cut.bottom - s_ext, cut.right + 50, cut.top + n_ext)
    )


def _promote_obs_m1_jumper_to_m2(ly: db.Layout, top: db.Cell) -> int:
    """Promote ECO02V _024151_ Metal1 jumper off sg13g2_nor2_2/net1 OBS onto DRC-clean Metal2."""
    li_v1, li_v2 = ly.find_layer(19, 0), ly.find_layer(29, 0)
    v1_a = _find_single_via_insts(ly, top, li_v1, db.Box(1232530, 78010, 1232750, 78230))
    v1_b = _find_single_via_insts(ly, top, li_v1, db.Box(1233490, 78430, 1233710, 78650))
    v2_n = _find_single_via_insts(ly, top, li_v2, db.Box(1233010, 78430, 1233230, 78650))
    v2_s = _find_single_via_insts(ly, top, li_v2, db.Box(1233490, 77590, 1233710, 77810))
    if not all([len(v1_a) == 1, len(v1_b) == 1, len(v2_n) == 1, len(v2_s) == 1]):
        return 0
    for inst in (v1_a[0], v1_b[0], v2_n[0], v2_s[0]):
        top.erase(inst)
    _subtract_box_on_top_layer(top.shapes(ly.find_layer(8, 0)), db.Box(1232500, 78000, 1233720, 78660))
    _insert_ew50_via2(top, db.Box(1233025, 78445, 1233215, 78635), 5, 50)
    _insert_ew50_via2(top, db.Box(1233505, 77605, 1233695, 77795), 50, 5)
    m2_shps = top.shapes(ly.find_layer(10, 0))
    m2_shps.insert(db.Box(1232540, 78020, 1233700, 78220))
    m2_shps.insert(db.Box(1233500, 78020, 1233700, 78640))
    return 1


def merge_and_audit_v7_macro_gds(
    def_path: pathlib.Path,
    sram_type: str,
    gds_out: pathlib.Path,
) -> Dict[str, object]:
    """Merge routed macro DEF with real transistor GDSII, finish boxed M3 pads, and audit."""
    ly = _merge_def_real_silicon(def_path, sram_type)
    top = ly.top_cell()
    _snap_top_routing_to_5nm(ly, top)
    sram_bbs = _find_sram_bboxes(ly, top)
    nw_closed = _close_sram_halo_nwell_steps(ly, top, sram_bbs)
    m2_jumpered = _promote_obs_m1_jumper_to_m2(ly, top)
    patch_stats = _patch_stacked_via_minarea(ly, top, sram_bbs)
    notches_closed = _close_same_wire_notches(ly, top, sram_bbs)
    m1_notches = _close_m1_same_wire_notches(ly, top, sram_bbs)
    m1_fixed, m1_left = _finish_m1_minarea_pads(ly, top, sram_bbs)
    v7_fixed, v7_left = _finish_boxed_m3_pads(ly, top, sram_bbs)
    if "Metal3" in patch_stats:
        patch_stats["Metal3"]["patched"] = int(patch_stats["Metal3"]["patched"]) + v7_fixed
        patch_stats["Metal3"]["unpatched"] = v7_left
    patch_stats["Metal1"] = {"small": m1_fixed + m1_left, "patched": m1_fixed, "unpatched": m1_left}
    gds_out.parent.mkdir(parents=True, exist_ok=True)
    ly.write(str(gds_out))
    audit = audit_gds_layout(gds_out)
    audit["macro_resolution_mode"] = 0
    audit["cmp_dummy_fill_applied"] = False
    audit["minarea_patch_stats"] = patch_stats
    audit["same_wire_notches_closed"] = notches_closed + m1_notches
    audit["sram_halo_nwell_steps_closed"] = nw_closed
    audit["v7_boxed_m3_pads_closed"] = v7_fixed
    audit["v7_m1_minarea_pads_closed"] = m1_fixed
    audit["v7_m1_notches_closed"] = m1_notches
    audit["v7_obs_m1_jumpers_promoted"] = m2_jumpered
    return audit


def _execute_v7_cli(args: argparse.Namespace) -> Dict[str, object]:
    """Dispatch CLI arguments to standalone GDS audit or full V7 DEF->GDS merge."""
    if args.audit_only_gds:
        return audit_gds_layout(pathlib.Path(args.audit_only_gds))
    if not all([args.def_in, args.sram_type, args.gds_out]):
        raise SystemExit("--def-in, --sram-type, and --gds-out required unless --audit-only-gds set")
    return merge_and_audit_v7_macro_gds(
        pathlib.Path(args.def_in),
        args.sram_type,
        pathlib.Path(args.gds_out),
    )


def main() -> int:
    """CLI entry point for V7 Gate 38A real SG13G2 DEF->GDSII merge and layer audit."""
    ap = argparse.ArgumentParser(description="V7 Gate 38A Real SG13G2 DEF->GDSII Merge & Boxed-Via Finisher")
    ap.add_argument("--def-in", default="")
    ap.add_argument("--sram-type", default="")
    ap.add_argument("--gds-out", default="")
    ap.add_argument("--audit-only-gds", default="")
    ap.add_argument("--audit-json-out", required=True)
    args = ap.parse_args()
    res = _execute_v7_cli(args)
    out_p = pathlib.Path(args.audit_json_out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"gds_path": res["gds_path"], "passed": res["passed"], "ghost_cell_count": res["ghost_cell_count"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
