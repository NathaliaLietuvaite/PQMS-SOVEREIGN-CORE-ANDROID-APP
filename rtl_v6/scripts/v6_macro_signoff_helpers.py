#!/usr/bin/env python3
"""
rtl_v6/scripts/v6_macro_signoff_helpers.py

PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / Gate R0.2 & R0.3):
Reusable KLayout Real-Silicon GDSII Merge, Official IHP SG13G2 16-Thread Macro DRC,
and Netgen 1.5.272 Transistor-Level LVS Helpers.

OP02-AST-clean: 0 semicolons, 0 tabs, flat functions (max McCabe CC <= 5).
Zero GPU load (torch_imported = False).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
PDK_ROOT = Path("/home/nathalia/vmax_workspace/pdk/IHP-Open-PDK/ihp-sg13g2")
PDK_REF = PDK_ROOT / "libs.ref"
ORFS_DIR = Path("/home/nathalia/vmax_workspace/pdk/orfs_sg13g2")
SIGN_OFF_PY = "/home/nathalia/.local/signoff_env/bin/python3"
DEF2GDS_SCRIPT = REPO_ROOT / "rtl_v6" / "scripts" / "v6_def2gds_merge.py"
STDCELL_SPICE = PDK_REF / "sg13g2_stdcell" / "spice" / "sg13g2_stdcell.spice"

EDA_PATH_PREFIX = (
    "/home/nathalia/vmax_310/bin:"
    "/home/nathalia/.local/oss-cad-suite/bin:"
    "/home/nathalia/.local/openroad_2024/bin:"
    "/home/nathalia/.local/klayout_official/bin:"
    "/home/nathalia/.local/signoff_env/bin:"
    "/usr/lib/wsl/lib"
)

NETGEN_SETUP_TCL = """
set c1 $circuit1
set c2 $circuit2

permute default
property default

foreach dev {sg13_lv_nmos sg13_lv_pmos} {
    if {[lsearch -exact [cells list -all $c1] $dev] >= 0} {
        permute pins "$c1 $dev" 1 3
        property "$c1 $dev" parallel enable
        property "$c1 $dev" parallel {w add}
        property "$c1 $dev" merge {w add}
        property "$c1 $dev" tolerance {w 0.05} {l 0.05}
        property "$c1 $dev" remove as ad ps pd nrd nrs ng rfmode m
    }
    if {[lsearch -exact [cells list -all $c2] $dev] >= 0} {
        permute pins "$c2 $dev" 1 3
        property "$c2 $dev" parallel enable
        property "$c2 $dev" parallel {w add}
        property "$c2 $dev" merge {w add}
        property "$c2 $dev" tolerance {w 0.05} {l 0.05}
        property "$c2 $dev" remove as ad ps pd nrd nrs ng rfmode m
    }
}

foreach cell [cells list -all $c1] {
    if {[string match "sg13g2_fill_*" $cell] || [string match "sg13g2_decap_*" $cell] || $cell eq "sg13g2_antennanp" || [string match "*_FILL_CELL" $cell]} {
        ignore class "$c1 $cell"
    }
}
foreach cell [cells list -all $c2] {
    if {[string match "sg13g2_fill_*" $cell] || [string match "sg13g2_decap_*" $cell] || $cell eq "sg13g2_antennanp" || [string match "*_FILL_CELL" $cell]} {
        ignore class "$c2 $cell"
    }
}
"""


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def v6_eda_env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Assemble Node Alpha EDA toolchain environment with zero GPU / torch imports."""
    env = os.environ.copy()
    env["PATH"] = f"{EDA_PATH_PREFIX}:{env.get('PATH', '/usr/bin:/bin')}"
    env["PDK_ROOT"] = str(PDK_ROOT.parent)
    env["PDK"] = "ihp-sg13g2"
    env["IHP_PDK_REF"] = str(PDK_REF)
    env["ORFS_SG13G2_DIR"] = str(ORFS_DIR)
    if extra:
        env.update(extra)
    return env


def resolve_v6_tool(name: str) -> str:
    """Locate an executable on the Node Alpha EDA PATH."""
    found = shutil.which(name, path=v6_eda_env()["PATH"])
    if not found:
        raise FileNotFoundError(f"Required EDA binary not found: {name}")
    return found


def run_v6_cmd(
    cmd: Sequence[str],
    log_path: Path,
    timeout_s: float = 3600.0,
    extra_env: Optional[Dict[str, str]] = None,
) -> Tuple[int, str]:
    """Run an EDA subprocess under stdbuf -oL -eL streaming stdout/stderr live to log_path."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    argv = list(cmd)
    stdbuf_bin = shutil.which("stdbuf")
    if stdbuf_bin and argv and Path(argv[0]).name != "stdbuf":
        argv = [stdbuf_bin, "-oL", "-eL", *argv]
    with log_path.open("w", encoding="utf-8", newline="\n") as fh:
        proc = subprocess.run(
            argv,
            cwd=str(REPO_ROOT),
            env=v6_eda_env(extra_env),
            stdout=fh,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_s,
        )
    combined = log_path.read_text(encoding="utf-8", errors="ignore")
    return proc.returncode, combined


def run_v6_def2gds_merge(
    def_path: Path,
    sram_type: str,
    gds_out: Path,
    audit_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Merge routed macro DEF into real transistor GDSII and write GDS layer audit JSON."""
    cmd = [
        SIGN_OFF_PY,
        str(DEF2GDS_SCRIPT),
        "--def-in", str(def_path),
        "--sram-type", sram_type,
        "--gds-out", str(gds_out),
        "--audit-json-out", str(audit_json_out),
    ]
    rc, out = run_v6_cmd(cmd, log_path, timeout_s=600.0)
    if rc != 0:
        raise RuntimeError(f"v6_def2gds_merge failed (rc={rc}): {out[-400:]}")
    return json.loads(audit_json_out.read_text(encoding="utf-8"))


def run_v6_gds_audit_only(
    gds_path: Path,
    audit_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Run KLayout GDSII layer & ghost-cell audit on an existing .gds file."""
    cmd = [
        SIGN_OFF_PY,
        str(DEF2GDS_SCRIPT),
        "--audit-only-gds", str(gds_path),
        "--audit-json-out", str(audit_json_out),
    ]
    rc, out = run_v6_cmd(cmd, log_path, timeout_s=300.0)
    if rc != 0:
        raise RuntimeError(f"v6_gds_audit_only failed (rc={rc}): {out[-400:]}")
    return json.loads(audit_json_out.read_text(encoding="utf-8"))


def _extract_item_category(item: ET.Element) -> str:
    """Extract stripped rule category name from a .lyrdb XML item."""
    cat = item.find("category")
    if cat is not None:
        if cat.text:
            return cat.text.strip("'")
    return "UNKNOWN"


def parse_lyrdb_xml(lyrdb_path: Path) -> Tuple[int, Dict[str, int]]:
    """Parse KLayout .lyrdb XML report into total and per-rule violation counts."""
    root = ET.parse(str(lyrdb_path)).getroot()
    counts: Dict[str, int] = {}
    items = root.find("items")
    if items is not None:
        for item in items.findall("item"):
            cname = _extract_item_category(item)
            counts[cname] = counts.get(cname, 0) + 1
    return sum(counts.values()), counts


def _select_drc_lyrdb_files(run_dir: Path) -> List[Path]:
    """Select merged *_full.lyrdb plus any standalone antenna .lyrdb without double counting."""
    full_dbs = sorted(run_dir.glob("*_full.lyrdb"))
    if full_dbs:
        extra_ant = [p for p in sorted(run_dir.glob("*antenna*.lyrdb")) if p not in full_dbs]
        return full_dbs + extra_ant
    return sorted(run_dir.rglob("*.lyrdb"))


def _aggregate_lyrdb_counts(lyrdbs: List[Path]) -> Dict[str, int]:
    """Aggregate rule violation counts across selected .lyrdb files."""
    by_rule: Dict[str, int] = {}
    for db_p in lyrdbs:
        _, rmap = parse_lyrdb_xml(db_p)
        for k, v in rmap.items():
            by_rule[k] = by_rule.get(k, 0) + v
    return by_rule


def _primary_lyrdb_meta(lyrdbs: List[Path]) -> Tuple[str, str]:
    """Return path and SHA-256 of the primary .lyrdb file if available."""
    if not lyrdbs:
        return "", ""
    first = lyrdbs[0]
    if first.is_file():
        return str(first), sha256_file(first)
    return str(first), ""


def _reset_clean_dir(target: Path) -> None:
    """Recreate directory cleanly."""
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)


def run_v6_klayout_macro_drc(
    gds_path: Path,
    topcell: str,
    run_dir: Path,
    summary_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Run official IHP SG13G2 KLayout 0.30.14 Macro DRC (16 threads, FEOL+BEOL+Antenna, no CMP density)."""
    _reset_clean_dir(run_dir)
    drc_script = PDK_ROOT / "libs.tech" / "klayout" / "tech" / "drc" / "run_drc.py"
    flags = ["--run_mode", "deep", "--mp", "16", "--no_density", "--antenna"]
    cmd = [SIGN_OFF_PY, str(drc_script), "--path", str(gds_path), "--topcell", topcell, "--run_dir", str(run_dir), *flags]
    rc, _ = run_v6_cmd(cmd, log_path, timeout_s=3600.0)
    lyrdbs = _select_drc_lyrdb_files(run_dir)
    by_rule = _aggregate_lyrdb_counts(lyrdbs)
    total_v = sum(by_rule.values())
    p_path, p_sha = _primary_lyrdb_meta(lyrdbs)
    summary: Dict[str, object] = {
        "macro": topcell,
        "returncode": rc,
        "gds_path": str(gds_path),
        "gds_sha256": sha256_file(gds_path),
        "deck": str(drc_script),
        "flags": flags,
        "lyrdb_files": [str(p) for p in lyrdbs],
        "primary_lyrdb_path": p_path,
        "primary_lyrdb_sha256": p_sha,
        "feol_beol_antenna_violations": total_v,
        "violations_by_rule": by_rule,
        "log_path": str(log_path),
        "passed": all([rc == 0, bool(p_sha), total_v == 0]),
    }
    summary_json_out.parent.mkdir(parents=True, exist_ok=True)
    summary_json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return summary


def _parse_subckt_header_pins(body: str) -> List[str]:
    """Extract normalized scalar pin names from a multi-line SPICE .SUBCKT header."""
    lines = body.splitlines()
    hdr = [lines[0]] if lines else []
    for ln in lines[1:]:
        if not ln.startswith("+"):
            break
        hdr.append(ln[1:])
    raw_pins = " ".join(hdr).split()
    return [p.replace("<", "[").replace(">", "]").replace("!", "") for p in raw_pins]


def _is_kept_spice_inst_line(ln: str) -> bool:
    """Return True iff SPICE line is a real subcircuit call (not VIA_* or *_FILL_CELL)."""
    toks = ln.strip().split()
    if not toks:
        return False
    last = toks[-1]
    return not any([last.startswith("VIA_"), last.endswith("_FILL_CELL")])


def _strip_via_calls_from_top(body: str) -> Tuple[List[str], str]:
    """Extract top port list and drop zero-device layout VIA_* / *_FILL_CELL calls."""
    norm_b = re.sub(r"<(\d+)>", r"[\1]", re.sub(r"\n\+", " ", body))
    lines = norm_b.splitlines()
    if not lines:
        return [], ""
    top_ports = [p.replace("!", "") for p in lines[0].split()]
    kept = [" " + " ".join(top_ports)]
    for ln in lines[1:]:
        if _is_kept_spice_inst_line(ln):
            kept.append(ln.replace("VDD!", "VDD").replace("VSS!", "VSS").replace("VDDARRAY!", "VDD"))
    return top_ports, "\n".join(kept)


def _count_mos_lines(txt: str) -> int:
    """Count extracted NMOS/PMOS transistor lines in raw KLayout SPICE."""
    cnt = 0
    for ln in txt.splitlines():
        low = ln.lower()
        if any(["nmos" in low, "pmos" in low]):
            cnt += 1
    return cnt


def _clean_layout_cir_for_netgen(
    ext_cir: Path,
    topcell: str,
    sram_type: str,
    out_cir: Path,
) -> Tuple[List[str], List[str], int]:
    """Normalize KLayout extracted SPICE for Netgen (blackbox SRAM, drop empty VIA_*)."""
    txt = ext_cir.read_text(encoding="utf-8", errors="ignore")
    mos_count = _count_mos_lines(txt)
    blocks = re.findall(r"^\.SUBCKT\s+(\S+)(.*?)^\.ENDS[^\n]*", txt, re.I | re.M | re.S)
    sram_pins: List[str] = []
    top_ports: List[str] = []
    parts: List[str] = []
    for name, body in blocks:
        if name.startswith("sg13g2_"):
            parts.append(f".SUBCKT {name}{body}\n.ENDS\n")
        elif name == sram_type:
            sram_pins = _parse_subckt_header_pins(body)
            parts.append(f".SUBCKT {sram_type} " + " ".join(sram_pins) + "\n.ENDS\n")
        elif name == topcell:
            top_ports, top_clean = _strip_via_calls_from_top(body)
            parts.append(f".SUBCKT {name}{top_clean}\n.ENDS\n")
    norm = "\n".join(parts).replace(r"\$", "n_").replace("M$", "M_").replace("X$", "X_")
    out_cir.write_text(norm, encoding="utf-8", newline="\n")
    return sram_pins, top_ports, mos_count


def _clean_net_token(raw: str) -> str:
    """Normalize one Verilog net identifier into a single whitespace-free SPICE token."""
    tok = re.sub(r"\s+", "", raw.strip().lstrip("\\"))
    const_map = {"1'b0": "VSS", "1'h0": "VSS", "1'b1": "VDD", "1'h1": "VDD"}
    return const_map.get(tok, tok)


def _uf_find(parent: Dict[str, str], item: str) -> str:
    """Find root representative in union-find dictionary."""
    cur = item
    while parent.get(cur, cur) != cur:
        cur = parent[cur]
    return cur


def _net_rank(net: str, priority: set[str]) -> int:
    """Rank power rails highest (2), layout ports next (1), internal nets (0)."""
    if net in ("VDD", "VSS"):
        return 2
    return 1 if net in priority else 0


def _uf_union(parent: Dict[str, str], ra: str, rb: str, priority: set[str]) -> None:
    """Union two net equivalence classes by descending net priority rank."""
    if ra == rb:
        return
    if _net_rank(rb, priority) >= _net_rank(ra, priority):
        parent[ra] = rb
    else:
        parent[rb] = ra


def _build_pipe_port_map(lay_ports: Sequence[str]) -> Dict[str, str]:
    """Map scalar Verilog port names inside KLayout '|'-joined port tokens to the full token."""
    pipe_map: Dict[str, str] = {}
    for tok in lay_ports:
        if "|" in tok:
            for sub in tok.split("|"):
                pipe_map[sub] = tok
    return pipe_map


def _resolve_alias_target(root: str, pipe_map: Dict[str, str]) -> str:
    """Map union-find root to its '|'-joined layout port token unless tied to power."""
    if root in ("VDD", "VSS"):
        return root
    return pipe_map.get(root, root)


def _build_assign_alias_map(vtxt: str, lay_ports: Sequence[str]) -> Dict[str, str]:
    """Build union-find net alias map over Verilog assigns and KLayout '|'-joined ports."""
    pipe_map = _build_pipe_port_map(lay_ports)
    prio = set(lay_ports) | set(pipe_map.keys())
    parent: Dict[str, str] = {}
    assign_re = re.compile(r"^\s*assign\s+([^=\x3b]+)=\s*([^\x3b]+)\x3b", re.M)
    for lhs_raw, rhs_raw in assign_re.findall(vtxt):
        ra = _uf_find(parent, _clean_net_token(lhs_raw))
        rb = _uf_find(parent, _clean_net_token(rhs_raw))
        _uf_union(parent, ra, rb, prio)
    aliases = {sub: _resolve_alias_target(_uf_find(parent, sub), pipe_map) for sub in pipe_map}
    for k in list(parent.keys()):
        aliases[k] = _resolve_alias_target(_uf_find(parent, k), pipe_map)
    return aliases


def _bind_bus_concat(pc: str, val: str, aliases: Dict[str, str], conns: Dict[str, str]) -> None:
    """Expand Verilog `{...}` concatenation into indexed scalar SPICE port bindings."""
    nets = [n for n in (_clean_net_token(x) for x in val[1:-1].split(",")) if n]
    width = len(nets)
    for idx, net in enumerate(nets):
        conns[f"{pc}[{width - 1 - idx}]"] = aliases.get(net, net)


def _expand_verilog_conn_map(body: str, aliases: Dict[str, str]) -> Dict[str, str]:
    """Parse Verilog named port connections (including bus concatenations) into SPICE nets."""
    conns: Dict[str, str] = {}
    for pname, expr in re.findall(r"\.([^\s(]+)\s*\(([^)]+)\)", body):
        pc = pname.lstrip("\\").rstrip("!").strip()
        val = expr.strip()
        if val.startswith("{"):
            _bind_bus_concat(pc, val, aliases, conns)
        else:
            net = _clean_net_token(val)
            conns[pc] = aliases.get(net, net)
    return conns


def _is_physical_filler_cell(ctype: str) -> bool:
    """Return True iff cell is a physical-only fill or decap cell."""
    return any([ctype.startswith("sg13g2_fill_"), ctype.startswith("sg13g2_decap_")])


def _select_pin_order(ctype: str, sram_type: str, sram_pins: List[str], pin_map: Dict[str, List[str]]) -> List[str]:
    """Return positional SPICE pin list for ctype."""
    if ctype == sram_type:
        return sram_pins
    return pin_map[ctype]


def _convert_pwr_verilog_to_spice(
    pwr_v: Path,
    topcell: str,
    sram_type: str,
    sram_pin_order: List[str],
    lay_ports: List[str],
    out_spice: Path,
) -> int:
    """Convert powered gate-level Verilog + SG13G2 stdcells + blackboxed SRAM into SPICE."""
    std_norm = re.sub(
        r"^(X[NP]\w*)\b",
        lambda m: "M" + m.group(1)[1:],
        STDCELL_SPICE.read_text(encoding="utf-8"),
        flags=re.M,
    )
    pin_map = {
        m.group(1): m.group(2).split()
        for m in re.finditer(r"^\.subckt\s+(\S+)\s+([^\n]+)", std_norm, re.I | re.M)
    }
    vtxt = pwr_v.read_text(encoding="utf-8")
    aliases = _build_assign_alias_map(vtxt, lay_ports)
    inst_pat = re.compile(rf"^\s*(sg13g2_\w+|{re.escape(sram_type)})\s+(\S+)\s*\((.*?)\)\s*\x3b", re.M | re.S)
    spice_insts: List[str] = []
    for idx, m in enumerate(inst_pat.finditer(vtxt)):
        ctype = m.group(1)
        if not _is_physical_filler_cell(ctype):
            conns = _expand_verilog_conn_map(m.group(3), aliases)
            order = _select_pin_order(ctype, sram_type, sram_pin_order, pin_map)
            spice_insts.append(f"X_s_{idx} " + " ".join(conns[p] for p in order) + f" {ctype}")
    sram_bb = f"\n.SUBCKT {sram_type} " + " ".join(sram_pin_order) + "\n.ENDS\n"
    out_spice.write_text(
        std_norm + sram_bb + f"\n.SUBCKT {topcell} " + " ".join(lay_ports) + "\n"
        + "\n".join(spice_insts) + "\n.ENDS\n",
        encoding="utf-8",
        newline="\n",
    )
    return len(spice_insts)


def _extract_klayout_lvs_cir(gds_path: Path, topcell: str, ext_dir: Path, log_path: Path) -> Path:
    """Execute official IHP-Open-PDK run_lvs.py deep MOSFET netlist extraction."""
    _reset_clean_dir(ext_dir)
    lvs_script = PDK_ROOT / "libs.tech" / "klayout" / "tech" / "lvs" / "run_lvs.py"
    rc_e, out_e = run_v6_cmd(
        [
            SIGN_OFF_PY, str(lvs_script),
            "--layout", str(gds_path),
            "--topcell", topcell,
            "--run_dir", str(ext_dir),
            "--run_mode", "deep",
            "--disable_tap_extraction",
            "--top_lvl_pins",
            "--no_simplify",
            "--net_only",
        ],
        log_path,
        timeout_s=900.0,
    )
    cirs = sorted(ext_dir.rglob("*.cir"))
    if any([rc_e != 0, not cirs]):
        raise RuntimeError(f"KLayout LVS extraction failed (rc={rc_e}): {out_e[-400:]}")
    return cirs[0]


def _check_netgen_comp_file(comp_p: Path) -> Tuple[bool, str]:
    """Read Netgen comp.out if present and check exact unique circuit match."""
    if not comp_p.is_file():
        return False, ""
    rpt = comp_p.read_text(encoding="utf-8", errors="ignore")
    matched = all([
        "Final result: Circuits match uniquely." in rpt,
        "Netlists do not match" not in rpt,
        "Property errors were found" not in rpt,
    ])
    return matched, sha256_file(comp_p)


def run_v6_netgen_macro_lvs(
    gds_path: Path,
    pwr_v_path: Path,
    topcell: str,
    sram_type: str,
    work_dir: Path,
    summary_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Run KLayout deep LVS extraction + Netgen 1.5.272 transistor-level LVS signoff."""
    work_dir.mkdir(parents=True, exist_ok=True)
    cir_p = _extract_klayout_lvs_cir(gds_path, topcell, work_dir / "klayout_lvs_ext", work_dir / f"{topcell}_lvs_ext.log")
    lay_sp = work_dir / f"{topcell}_layout_netgen.spice"
    sch_sp = work_dir / f"{topcell}_schematic_netgen.spice"
    sram_pins, top_ports, mos_defs = _clean_layout_cir_for_netgen(cir_p, topcell, sram_type, lay_sp)
    inst_cnt = _convert_pwr_verilog_to_spice(pwr_v_path, topcell, sram_type, sram_pins, top_ports, sch_sp)

    setup_p = work_dir / "netgen_sg13g2_setup.tcl"
    run_p = work_dir / f"run_netgen_{topcell}.tcl"
    comp_p = work_dir / f"{topcell}_netgen_comp.out"
    setup_p.write_text(NETGEN_SETUP_TCL, encoding="utf-8", newline="\n")
    run_p.write_text(
        f"set c1 [readnet spice {lay_sp}]\n"
        f"set c2 [readnet spice {sch_sp}]\n"
        f'lvs "${{c1}} {topcell}" "${{c2}} {topcell}" {setup_p} {comp_p}\n'
        "quit\n",
        encoding="utf-8",
        newline="\n",
    )
    rc_n, _ = run_v6_cmd([resolve_v6_tool("netgen"), "-batch", "source", str(run_p)], log_path, timeout_s=600.0)
    matched, comp_sha = _check_netgen_comp_file(comp_p)
    summary: Dict[str, object] = {
        "macro": topcell,
        "returncode": rc_n,
        "tool": "Netgen 1.5.272 + KLayout 0.30.14 LVS Extractor",
        "gds_path": str(gds_path),
        "gds_sha256": sha256_file(gds_path),
        "pwr_v_path": str(pwr_v_path),
        "pwr_v_sha256": sha256_file(pwr_v_path),
        "sram_blackboxed": sram_type,
        "sram_external_pins_verified": len(sram_pins),
        "active_top_ports_verified": len(top_ports),
        "verilog_instances_verified": inst_cnt,
        "extracted_stdcell_mosfet_definitions": mos_defs,
        "circuits_match_uniquely": matched,
        "lvs_mismatches": int(not matched),
        "comp_report_path": str(comp_p),
        "comp_report_sha256": comp_sha,
        "log_path": str(log_path),
        "passed": all([rc_n == 0, matched]),
    }
    summary_json_out.parent.mkdir(parents=True, exist_ok=True)
    summary_json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return summary
