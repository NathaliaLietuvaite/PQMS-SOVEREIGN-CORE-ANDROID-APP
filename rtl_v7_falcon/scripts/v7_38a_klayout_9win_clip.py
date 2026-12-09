#!/usr/bin/env python3
"""
rtl_v7_falcon/scripts/v7_38a_klayout_9win_clip.py

Flattened +-15.0 um disjoint-union GDSII clip generator for KLayout 0.30.14 (-b -r).
Merges overlapping +-15.0 um windows into disjoint union boxes so every +-11.0 um
interior lies >= 4.0 um away from any clip boundary.
OP02-AST-clean: 0 semicolons, 0 tabs, flat functions (McCabe CC <= 5).
"""

import pya

CENTERS_UM = [
    (1480.32, 481.95),
    (1362.24, 81.27),
    (1419.36, 481.95),
    (1594.08, 481.95),
    (1459.68, 100.17),
    (1417.92, 478.17),
    (1211.04, 519.75),
    (1125.12, 209.79),
    (1241.28, 459.27),
    (1441.44, 100.17),
    (1600.32, 66.15),
    (1803.36, 69.93),
    (1807.20, 69.93),
    (1208.64, 98.28),
    (1306.56, 97.02),
    (1297.80, 76.20),
    (1077.60, 199.50),
    (1479.36, 122.85),
    (1460.64, 504.63),
    (1489.92, 134.19),
    (1223.52, 481.95),
    (1041.60, 194.67),
    (940.80, 258.93),
]


def _boxes_overlap(a, b):
    """Return True if two integer DBU boxes overlap or touch."""
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def _merge_once(boxes):
    """Perform one greedy merge pass over overlapping integer boxes."""
    out = []
    merged = False
    for bx in boxes:
        hit = False
        for idx, ex in enumerate(out):
            if _boxes_overlap(bx, ex):
                out[idx] = (min(bx[0], ex[0]), min(bx[1], ex[1]), max(bx[2], ex[2]), max(bx[3], ex[3]))
                hit = True
                merged = True
                break
        if not hit:
            out.append(bx)
    return out, merged


def build_disjoint_union_boxes(dbu_um, radius_um=15.0):
    """Build disjoint union pya.Box list covering +-radius_um around all 9 Oasis centers."""
    scale = round(1.0 / dbu_um)
    rad = int(round(radius_um * scale))
    raw = [(int(round(cx * scale)) - rad, int(round(cy * scale)) - rad, int(round(cx * scale)) + rad, int(round(cy * scale)) + rad) for cx, cy in CENTERS_UM]
    changed = True
    while changed:
        raw, changed = _merge_once(raw)
    return [pya.Box(x1, y1, x2, y2) for x1, y1, x2, y2 in raw]


def run_clip_main(in_gds, out_gds, top_name):
    """Read full macro GDSII, clip disjoint +-15 um windows, flatten, and save clip GDSII."""
    ly = pya.Layout()
    ly.read(in_gds)
    src_top = ly.cell(top_name)
    boxes = build_disjoint_union_boxes(ly.dbu, 15.0)
    dst = pya.Layout()
    dst.dbu = ly.dbu
    cis = ly.multi_clip_into(src_top.cell_index(), dst, boxes)
    tc = dst.create_cell(f"{top_name}_9win_clip")
    for ci in cis:
        tc.insert(pya.CellInstArray(ci, pya.Trans()))
    tc.flatten(True)
    dst.write(out_gds)
    print(f"V7_KLAYOUT_9WIN_CLIP_OK: union_boxes={len(boxes)} out={out_gds}")


if "src_gds" in globals() and "dst_gds" in globals():
    run_clip_main(globals()["src_gds"], globals()["dst_gds"], globals().get("topcell", "jedi_central_spine"))
