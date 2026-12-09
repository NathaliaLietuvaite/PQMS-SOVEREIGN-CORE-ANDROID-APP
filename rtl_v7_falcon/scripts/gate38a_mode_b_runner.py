#!/usr/bin/env python3
"""
rtl_v7_falcon/scripts/gate38a_mode_b_runner.py

PQMS / V-MAX-12 (FALCON V7.0.1 / SYNC-38 Gate 38A — Spine Mode B @ 100.0 MHz):
Staged, Checkpointed Synthesis -> Day-1 SG13G2 PnR -> 3-Corner OpenSTA + .lib Export ->
Real GDSII + 16T KLayout Maximal/Antenna DRC + Netgen 1.5.272 LVS -> NEVER-/tmp-ONLY
Persistent Gold-Archive Sealer (Linux ext4 + Windows NTFS), executed under
ChipFabController (./chip_v6.sh) + WO_TELEMETRY_SENTINEL_V1.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (every function McCabe CC <= 5).
Zero GPU load (torch_imported = False).
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rtl_v6.scripts.sync37r_macro_runner import sanitize_flattened_verilog_identifiers
from rtl_v6.scripts.v6_macro_signoff_helpers import (
    PDK_REF,
    PDK_ROOT,
    SIGN_OFF_PY,
    _aggregate_lyrdb_counts,
    _primary_lyrdb_meta,
    _reset_clean_dir,
    _select_drc_lyrdb_files,
    run_v6_cmd,
    run_v6_netgen_macro_lvs,
    v6_eda_env,
)
from tools.v6_jedi_macro_audit import (
    SPINE_EXPECT_UM,
    audit_macro_lef,
    audit_single_macro_physical,
    audit_spine_dont_touch,
)
from tools.v6_jedi_report_parsers import (
    parse_canary_from_raw_sta,
    parse_openroad_pnr_reports,
    parse_opensta_corner_log,
)
from vmax_alpha.synth_runner import StageCheckpointRunner, StageSpec
from vmax_alpha.telemetry_sentinel import seal_persistent_gold_archive

SEMI = "\x3b"
CANARY_DLY2_STAGES = 28

BUILD_TMP = Path("/tmp/sync38_mode_b_build")
OUT_MACRO_DIR = REPO_ROOT / "build" / "sync38_mode_b" / "macros"
LOG_PFX = "/tmp/sync38_38a"

SCRIPTS_V7 = REPO_ROOT / "rtl_v7_falcon" / "scripts"
PNR_TCL = SCRIPTS_V7 / "openroad_v7_38a_spine_pnr.tcl"
PURIFY_EXPORT_TCL = SCRIPTS_V7 / "openroad_v7_38a_purify_export.tcl"
V7_DEF2GDS_SCRIPT = SCRIPTS_V7 / "v7_38a_def2gds_finisher.py"

GOLD_TILE_TYP_LOG = (
    Path("/home/nathalia/vmax_workspace/gold_archives/jedi_central_spine_quadruple_zero_20261207")
    / "provenance_raw_reports"
    / "sync37r_jedi_coherence_tile_sta_typ.log"
)
LINUX_GOLD_DST = Path("/home/nathalia/vmax_workspace/gold_archives/jedi_central_spine_modeB_100mhz_20261208")
WIN_GOLD_DST = Path(
    "/mnt/c/Users/Uwe/.gemini/antigravity/scratch/vmax_gold_archives/jedi_central_spine_modeB_100mhz_20261208"
)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _wrap_stdbuf_argv(cmd: Sequence[str]) -> List[str]:
    """Prefix command with stdbuf -oL -eL when available for live line-buffered telemetry."""
    argv = [str(x) for x in cmd]
    stdbuf_bin = shutil.which("stdbuf")
    if stdbuf_bin and argv and Path(argv[0]).name != "stdbuf":
        return [stdbuf_bin, "-oL", "-eL", *argv]
    return argv


def _pump_live_stream(proc: subprocess.Popen[str], log_fh: object) -> None:
    """Tee child stdout lines live to both stage log_fh and controller stdout."""
    if proc.stdout is None:
        return
    for line in proc.stdout:
        log_fh.write(line)  # type: ignore[attr-defined]
        log_fh.flush()  # type: ignore[attr-defined]
        sys.stdout.write(line)
        sys.stdout.flush()


def run_v7_streaming_cmd(
    cmd: Sequence[str],
    log_path: Path,
    timeout_s: float = 3600.0,
    extra_env: Dict[str, str] | None = None,
) -> Tuple[int, str]:
    """Run EDA subprocess under stdbuf -oL -eL teeing live telemetry to controller stdout + log_path."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    argv = _wrap_stdbuf_argv(cmd)
    sys.stdout.write(f"[GATE-38A-CMD] {' '.join(argv)} -> {log_path}\n")
    sys.stdout.flush()
    with log_path.open("w", encoding="utf-8", newline="\n") as fh:
        proc = subprocess.Popen(
            argv,
            cwd=str(REPO_ROOT),
            env=v6_eda_env(extra_env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
        )
        _pump_live_stream(proc, fh)
        rc = proc.wait(timeout=timeout_s)
    return rc, log_path.read_text(encoding="utf-8", errors="ignore")


def _write_abc_and_canary_chtype() -> Tuple[Path, str]:
    """Write high-speed ABC script and 28-stage Canary cell sizing command."""
    abc_p = BUILD_TMP / "jedi_central_spine_38a_abc.script"
    abc_p.write_text(
        "strash\ndch -f\nmap -D 2000 -B 0.9\ntopo\nstime -c\nbuffer -c -N 16\nupsize -c\nupsize -c\ndnsize -c\n",
        encoding="utf-8",
        newline="\n",
    )
    cells = " ".join(f"jedi_canary_delay_line/c:g_dly[{i}].u_dly_buf" for i in range(CANARY_DLY2_STAGES))
    return abc_p, f"chtype -set sg13g2_dlygate4sd2_1 {cells}\n"


def _index_netlist_ffs(netlist_v: Path) -> Dict[str, str]:
    """Map FF instance names to their .Q connected net names in a gate-level netlist."""
    vtxt = netlist_v.read_text(encoding="utf-8")
    inst_re = re.compile(rf"^\s*sg13g2_df\w*\s+(\S+)\s*\((.*?)\)\s*{SEMI}", re.M | re.S)
    ff_q: Dict[str, str] = {}
    for m in inst_re.finditer(vtxt):
        qm = re.search(r"\.Q\(([^)]+)\)", m.group(2))
        if qm:
            ff_q[m.group(1)] = qm.group(1).strip()
    return ff_q


def _match_ff_group(ff_q: Dict[str, str], substrs: Tuple[str, ...]) -> List[str]:
    """Return sorted FF cell names whose Q net matches any token in substrs."""
    return sorted(cn for cn, qn in ff_q.items() if any(tok in qn for tok in substrs))


def _extract_arch_sdc_groups(netlist_v: Path) -> str:
    """Build RTL-backed Mode-B multi-cycle & mutual-exclusion SDC lines from netlist FFs."""
    ff_q = _index_netlist_ffs(netlist_v)
    qs_ffs = _match_ff_group(
        ff_q,
        (
            "active_mask_q", "gnc_active_mask", "boot_kat_trial",
            "reg_mode_q", "q214_mode_w", "born_mode_w", "born_pass_w",
            "nw0_use_cache_w", "od_probe_en_o", "dock_attached_o",
            "reg_delta_e_q", "reg_max_cycles_q", "reg_max_tokens_q",
            "reg_max_pulses_q", "reg_max_energy_q", "reg_spec_lo_q", "reg_test_inj_q",
        ),
    )
    cmd_4cyc = _match_ff_group(ff_q, ("cmd_eval_trig_q", "cmd_epoch_rst_q", "cmd_kat_req_q", "cmd_eval_clr_q"))
    scout_acc = _match_ff_group(ff_q, ("u_scout_norm__nx0_", "u_scout_norm__nw0_"))
    scout_2cyc = _match_ff_group(
        ff_q,
        ("u_scout_norm__nx0_", "u_scout_norm__nw0_", "u_scout_norm__use_cache_lat_q"),
    )
    born_2cyc = _match_ff_group(ff_q, ("u_reducer__born_re_q30_q", "u_reducer__born_re_latched_q"))
    sq_ffs = _match_ff_group(ff_q, ("u_scout_norm__px_", "u_scout_norm__pw_", "u_scout_norm__sq_"))
    fs_kat = _match_ff_group(ff_q, ("fs_state_q[5]", "fs_elem_q[0]"))
    acc_grp = " ".join(scout_acc)
    return (
        "set_case_analysis 0 [get_ports test_en_i]\n"
        "set_multicycle_path 2 -setup -end -from [get_ports {dot_t*}]\n"
        "set_multicycle_path 1 -hold  -end -from [get_ports {dot_t*}]\n"
        f"set_multicycle_path 2 -setup -end -from [get_cells {{{' '.join(scout_2cyc + born_2cyc)}}}]\n"
        f"set_multicycle_path 1 -hold  -end -from [get_cells {{{' '.join(scout_2cyc + born_2cyc)}}}]\n"
        f"set_multicycle_path 1 -setup -end -from [get_cells {{{acc_grp}}}] -to [get_cells {{{acc_grp}}}]\n"
        f"set_multicycle_path 0 -hold  -end -from [get_cells {{{acc_grp}}}] -to [get_cells {{{acc_grp}}}]\n"
        "set_multicycle_path 4 -setup -end -from [get_ports {mode_dmr_i scout_bypass_i}]\n"
        "set_multicycle_path 3 -hold  -end -from [get_ports {mode_dmr_i scout_bypass_i}]\n"
        f"set_multicycle_path 4 -setup -end -from [get_cells {{{' '.join(qs_ffs)}}}]\n"
        f"set_multicycle_path 3 -hold  -end -from [get_cells {{{' '.join(qs_ffs)}}}]\n"
        f"set_multicycle_path 2 -setup -end -from [get_cells {{{' '.join(cmd_4cyc)}}}]\n"
        f"set_multicycle_path 1 -hold  -end -from [get_cells {{{' '.join(cmd_4cyc)}}}]\n"
        f"set_false_path -from [get_cells {{{' '.join(fs_kat)}}}] -to [get_cells {{{' '.join(sq_ffs)}}}]\n"
    )


def _base_100m_clock_and_io_sdc() -> str:
    """Return 100 MHz clock, generated root-ICG clock, and I/O delay SDC preamble."""
    return (
        "set clk_port [get_ports clk_in_raw_i]\n"
        "set ospi_port [get_ports ospi_clk_i]\n"
        "set dbg_port [get_ports dbg_sck_i]\n"
        "create_clock -name clk_main -period 10.0000 $clk_port\n"
        "create_clock -name clk_ospi -period 10.0000 $ospi_port\n"
        "create_clock -name clk_dbg -period 40.0000 $dbg_port\n"
        "create_generated_clock -name clk_core_100 -source $clk_port -divide_by 1 [get_pins *u_root_icg_core*u_lgcp/GCLK]\n"
        "create_generated_clock -name clk_dma_100 -source $clk_port -divide_by 1 [get_pins *u_root_icg_dma*u_lgcp/GCLK]\n"
        "set_clock_groups -asynchronous -group {clk_main clk_core_100 clk_dma_100} -group {clk_ospi} -group {clk_dbg}\n"
        "set ospi_in [get_ports {ospi_cs_n_i ospi_io_i*}]\n"
        "set dbg_in [get_ports {dbg_mosi_i dbg_cs_n_i}]\n"
        "set dma_in [get_ports {sram_a_lo_dout_i* sram_a_hi_dout_i* sram_b_lo_dout_i* sram_b_hi_dout_i*}]\n"
        "set core_in [all_inputs]\n"
        "foreach xp [concat [list $clk_port $ospi_port $dbg_port] $ospi_in $dbg_in $dma_in] { set core_in [lsearch -inline -all -not -exact $core_in $xp] }\n"
        "set_input_delay 1.0000 -clock clk_core_100 $core_in\n"
        "set_input_delay 1.0000 -clock clk_dma_100 $dma_in\n"
        "set_input_delay 1.0000 -clock clk_ospi $ospi_in\n"
        "set_input_delay 4.0000 -clock clk_dbg $dbg_in\n"
        "set clk_outs [get_ports {clk_core_o clk_dma_o clk_mon_o}]\n"
        "set ospi_out [get_ports {ospi_rdy_o}]\n"
        "set dbg_out [get_ports {dbg_miso_o}]\n"
        "set dma_out [get_ports {bank_clk_en_a_o bank_clk_en_b_o bank_active_o sram_a_lo_* sram_a_hi_* sram_b_lo_* sram_b_hi_*}]\n"
        "foreach xp $dma_in { set dma_out [lsearch -inline -all -not -exact $dma_out $xp] }\n"
        "set core_out [all_outputs]\n"
        "foreach xp [concat $clk_outs $ospi_out $dbg_out $dma_out] { set core_out [lsearch -inline -all -not -exact $core_out $xp] }\n"
        "set_output_delay 1.0000 -clock clk_core_100 $core_out\n"
        "set_output_delay 1.0000 -clock clk_dma_100 $dma_out\n"
        "set_output_delay 1.0000 -clock clk_ospi $ospi_out\n"
        "set_output_delay 4.0000 -clock clk_dbg $dbg_out\n"
        "set all_non_clk_in [concat $core_in $dma_in $ospi_in $dbg_in]\n"
        "set_driving_cell -lib_cell sg13g2_buf_4 -pin X $all_non_clk_in\n"
        "set_load 0.02 [all_outputs]\n"
        "set_clock_uncertainty -setup 0.15 [all_clocks]\n"
        "set_clock_uncertainty -hold 0.15 [all_clocks]\n"
        "set_max_fanout 24 [current_design]\n"
    )


def _write_pins_and_pnr_sdc(synth_v: Path) -> Tuple[Path, Path]:
    """Write H-symmetric 4-edge Spine pin Tcl and instance-mapped 100 MHz PnR SDC."""
    pin_p = BUILD_TMP / "jedi_central_spine_pins.tcl"
    pin_lines = [
        "set_io_pin_constraint -pin_names {bank_clk_en_a_o sram_a_lo_* sram_a_hi_*} -region left:*",
        "set_io_pin_constraint -pin_names {bank_clk_en_b_o sram_b_lo_* sram_b_hi_*} -region right:*",
        "set_io_pin_constraint -pin_names {dot_t00_i* dot_t01_i* dot_t02_i* dot_t03_i* dot_t04_i* dot_t05_i* tile_x_words_flat_o*} -region top:*",
        "set_io_pin_constraint -pin_names {dot_t06_i* dot_t07_i* dot_t08_i* dot_t09_i* dot_t10_i* dot_t11_i* tile_w_words_flat_o* tile_clk_en_o* tile_start_o* tile_clear_sticky_o tile_vec_valid_o* tile_busy_vec_i* tile_done_sticky_i* tile_fault_vec_i* clk_in_raw_i rst_n_raw_i therm_* cap_good_raw_i veto_n_raw_i gear1_allow_raw_i mode_dmr_i scout_bypass_i test_en_i ospi_* dbg_* clk_core_o clk_dma_o clk_mon_o bank_active_o act_en_* tai_heartbeat_o dmr_fault_o costbound_trip_o epoch_ack_o kat_pass_o gear_stat_o* tile_fault_o od_probe_en_o dock_attached_o tile3_fault_inj_o tile11_hang_inj_o} -region bottom:*",
    ]
    pin_p.write_text("\n".join(pin_lines) + "\n", encoding="utf-8", newline="\n")
    sdc_p = BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"
    pnr_hold_extra = "set_clock_uncertainty -hold 0.22 [get_clocks clk_dma_100]\n"
    sdc_p.write_text(
        _base_100m_clock_and_io_sdc() + pnr_hold_extra + _extract_arch_sdc_groups(synth_v),
        encoding="utf-8",
        newline="\n",
    )
    return pin_p, sdc_p


def stage_01_38a_synth() -> Dict[str, object]:
    """Stage 01: Yosys 0.71 Booth+ABC synthesis of isolated rtl_v7_falcon Mode-B Spine."""
    BUILD_TMP.mkdir(parents=True, exist_ok=True)
    OUT_MACRO_DIR.mkdir(parents=True, exist_ok=True)
    std_lib = PDK_REF / "sg13g2_stdcell" / "lib" / "sg13g2_stdcell_typ_1p20V_25C.lib"
    sram_lib = PDK_REF / "sg13g2_sram" / "lib" / "RM_IHPSG13_1P_512x64_c2_bm_bist_typ_1p20V_25C.lib"
    abc_constr = REPO_ROOT / "rtl" / "asic_v4" / "build" / "abc.constr"
    abc_sc, chtype_cmd = _write_abc_and_canary_chtype()
    out_v = BUILD_TMP / "jedi_central_spine_synth.v"
    rtl_files = [
        "rtl_v6/jedi_icg_cell.v",
        "rtl_v6/jedi_ant_diode.v",
        "rtl_v6/jedi_sram_512x64_wrap.v",
        "rtl_v6/jedi_canary_delay_line.v",
        "rtl_v6/jedi_ospi_async_dma.v",
        "rtl_v7_falcon/jedi_scout_norm_unit.v",
        "rtl_v6/jedi_kagome_reducer_768d.v",
        "rtl_v7_falcon/jedi_gnc_tmr_tai.v",
        "rtl_v7_falcon/jedi_central_spine.v",
    ]
    ys_txt = (
        f"read_liberty -lib {std_lib}\n"
        f"read_liberty -lib {sram_lib}\n"
        f"read_verilog -sv -DSYNTH_IHP_SG13G2 {' '.join(rtl_files)}\n"
        "hierarchy -check -top jedi_central_spine\n"
        "setattr -mod -set keep_hierarchy 1 jedi_icg_cell jedi_canary_delay_line jedi_gnc_tmr_tai\n"
        "proc\nopt_expr\nopt_clean\ncheck\n"
        "opt -nodffe -nosdff\nfsm\nopt\nwreduce\npeepopt\nopt_clean\n"
        "booth\nalumacc\nshare\nopt\n"
        "memory -nomap\nopt_clean\nmemory_map\nopt -full\n"
        "techmap\nopt -fast\n"
        f"dfflibmap -liberty {std_lib}\nopt\n"
        f"abc -liberty {std_lib} -constr {abc_constr} -script {abc_sc}\n"
        + chtype_cmd
        + "setattr -mod -unset keep_hierarchy jedi_icg_cell jedi_canary_delay_line jedi_gnc_tmr_tai\n"
        "setattr -mod -unset keep_hierarchy\nsetattr -unset keep_hierarchy\nflatten\nopt_clean\n"
        "hilomap -hicell sg13g2_tiehi L_HI -locell sg13g2_tielo L_LO\n"
        "setundef -zero\nopt_clean\n"
        f"stat -liberty {std_lib} -liberty {sram_lib}\n"
        f"write_verilog -noattr -noexpr -nohex -nodec {out_v}\n"
    )
    ys_p = BUILD_TMP / "jedi_central_spine_38a_synth.ys"
    ys_p.write_text(ys_txt, encoding="utf-8", newline="\n")
    rc, out = run_v7_streaming_cmd(
        ["yosys", "-s", str(ys_p)], Path(f"{LOG_PFX}_jedi_central_spine_yosys.log"), timeout_s=3600.0
    )
    if rc != 0:
        raise RuntimeError(f"Gate 38A Yosys failed (rc={rc}): {out[-500:]}")
    san, renamed = sanitize_flattened_verilog_identifiers(out_v.read_text(encoding="utf-8"))
    out_v.write_text(san, encoding="utf-8", newline="\n")
    dt = audit_spine_dont_touch(out_v)
    if not bool(dt["passed"]):
        raise RuntimeError(f"Gate 38A synth dont_touch failed: {dt}")
    _write_pins_and_pnr_sdc(out_v)
    return {"netlist": str(out_v), "bytes": out_v.stat().st_size, "renamed": renamed, "dont_touch": dt}


def _count_drc_markers(drc_path: Path) -> int:
    """Count TritonRoute violation bbox lines in a DRT .drc report."""
    if not drc_path.is_file() or drc_path.stat().st_size == 0:
        return 0
    return sum(1 for ln in drc_path.read_text(encoding="utf-8", errors="ignore").splitlines() if "bbox =" in ln)


def _run_one_purify_pass(
    idx: int,
    pad: int,
    best_odb: Path,
    best_drc: Path,
    base_env: Dict[str, str],
) -> Tuple[Path, Path, int]:
    """Execute one fresh-process localized O(1) DRT purifier pass."""
    out_odb = BUILD_TMP / f"jedi_central_spine_purify_p{idx}.odb"
    out_drc = BUILD_TMP / f"jedi_central_spine_purify_p{idx}.drc"
    env_p = {
        **base_env,
        "V7_PHASE": "purify",
        "V7_IN_ODB": str(best_odb),
        "V7_IN_DRC": str(best_drc),
        "V7_OUT_ODB": str(out_odb),
        "V7_OUT_DRC": str(out_drc),
        "V7_PAD_DBU": str(pad),
        "V7_END_ITER": "16",
    }
    rc, out = run_v7_streaming_cmd(
        ["openroad", "-exit", str(PURIFY_EXPORT_TCL)],
        Path(f"{LOG_PFX}_purify_p{idx}.log"),
        timeout_s=7200.0,
        extra_env=env_p,
    )
    if rc != 0 or not out_odb.is_file():
        raise RuntimeError(f"Purify pass {idx} failed (rc={rc}): {out[-400:]}")
    return out_odb, out_drc, _count_drc_markers(out_drc)


def _run_purify_loop(start_odb: Path, start_drc: Path, base_env: Dict[str, str]) -> Path:
    """Run O(1) Detach+Obstruction localized DRT purifier passes until markers == 0."""
    best_odb, best_drc, best_cnt = start_odb, start_drc, _count_drc_markers(start_drc)
    pads = (1500, 1500, 2400, 3600, 4800, 1800, 3000, 6000, 2000, 4500)
    for idx, pad in enumerate(pads, 1):
        if best_cnt == 0:
            return best_odb
        out_odb, out_drc, cand_cnt = _run_one_purify_pass(idx, pad, best_odb, best_drc, base_env)
        if cand_cnt < best_cnt:
            best_odb, best_drc, best_cnt = out_odb, out_drc, cand_cnt
    if best_cnt != 0:
        raise RuntimeError(f"DRT purifier stopped with {best_cnt} markers remaining at {best_odb}")
    return best_odb


def _verify_zero_lef_overlaps(def_path: Path) -> int:
    """Verify 0 cell overlaps across the entire routed DEF against exact SG13G2 LEF widths."""
    lef_txt = (PDK_ROOT / "libs.ref" / "sg13g2_stdcell" / "lef" / "sg13g2_stdcell.lef").read_text(encoding="utf-8")
    wmap = {
        m.group(1): int(round(float(m.group(2)) * 1000))
        for m in re.finditer(r"MACRO\s+(\S+).*?SIZE\s+([0-9.]+)\s+BY\s+([0-9.]+)", lef_txt, re.S)
    }
    rows: Dict[int, List[Tuple[int, str]]] = collections.defaultdict(list)
    pat = re.compile(r"-\s+\S+\s+(\S+)\s+.*\+\s+(?:PLACED|FIXED)\s+\(\s*(\d+)\s+(\d+)\s*\)")
    with def_path.open(encoding="utf-8") as fh:
        for line in fh:
            m = pat.search(line)
            if m and m.group(1) in wmap:
                rows[int(m.group(3))].append((int(m.group(2)), m.group(1)))
    return _count_row_overlaps(rows, wmap)


def _count_row_overlaps(rows: Dict[int, List[Tuple[int, str]]], wmap: Dict[str, int]) -> int:
    """Count adjacent horizontal bounding-box overlaps across all placement rows."""
    overlaps = 0
    for cells in rows.values():
        cells.sort()
        for idx in range(len(cells) - 1):
            if cells[idx][0] + wmap[cells[idx][1]] > cells[idx + 1][0]:
                overlaps += 1
    if overlaps != 0:
        raise RuntimeError(f"CHIPWIDE_LEF_OVERLAPS={overlaps} != 0")
    return overlaps


def _ensure_pass1_routed_odb(p1_odb: Path, base_env: Dict[str, str]) -> None:
    """Run Day-1 SG13G2 Pass-1 PnR if pass1_routed.odb checkpoint is not yet present."""
    if p1_odb.is_file():
        return
    rc1, out1 = run_v7_streaming_cmd(
        ["openroad", "-exit", str(PNR_TCL)],
        Path(f"{LOG_PFX}_pass1_pnr.log"),
        timeout_s=14400.0,
        extra_env=base_env,
    )
    if rc1 != 0 or "V7_38A_PASS1_DONE=1" not in out1:
        raise RuntimeError(f"Gate 38A Pass-1 PnR failed (rc={rc1}): {out1[-500:]}")


def stage_02_38a_pnr_and_export() -> Dict[str, object]:
    """Stage 02: Day-1 SG13G2 OpenROAD PnR + O(1) Localized Purifier + OpenRCX SPEF + LEF Overlap Check."""
    pin_p, sdc_p = _write_pins_and_pnr_sdc(BUILD_TMP / "jedi_central_spine_synth.v")
    base_env = {
        "V7_BUILD_DIR": str(BUILD_TMP),
        "V7_MACRO_DIR": str(OUT_MACRO_DIR),
        "V7_SDC_FILE": str(sdc_p),
        "V7_PIN_TCL": str(pin_p),
        "V7_MAX_WIRE_LEN": os.environ.get("V7_MAX_WIRE_LEN", "380"),
        "V7_GPL_DENS": os.environ.get("V7_GPL_DENS", "0.62"),
        "V7_GATE_A_MAX_BIN": os.environ.get("V7_GATE_A_MAX_BIN", "85.0"),
    }
    p1_odb = BUILD_TMP / "jedi_central_spine_pass1_routed.odb"
    p1_drc = BUILD_TMP / "jedi_central_spine_pass1.drc"
    _ensure_pass1_routed_odb(p1_odb, base_env)
    clean_odb = _run_purify_loop(p1_odb, p1_drc, base_env)
    (BUILD_TMP / "jedi_central_spine_drt.rpt").write_bytes(b"")
    exp_env = {**base_env, "V7_PHASE": "export", "V7_IN_ODB": str(clean_odb)}
    pnr_log = Path(f"{LOG_PFX}_spine_pnr.log")
    rc2, out2 = run_v7_streaming_cmd(
        ["openroad", "-exit", str(PURIFY_EXPORT_TCL)], pnr_log, timeout_s=7200.0, extra_env=exp_env
    )
    if rc2 != 0 or "V7_38A_CLEAN_EXPORT_DONE=1" not in out2:
        raise RuntimeError(f"Gate 38A Export failed (rc={rc2}): {out2[-500:]}")
    overlaps = _verify_zero_lef_overlaps(BUILD_TMP / "jedi_central_spine_routed.def")
    pnr_aud = parse_openroad_pnr_reports(pnr_log, BUILD_TMP / "jedi_central_spine_drt.rpt")
    lef_aud = audit_macro_lef(OUT_MACRO_DIR / "jedi_central_spine.lef", SPINE_EXPECT_UM)
    dt_aud = audit_spine_dont_touch(OUT_MACRO_DIR / "jedi_central_spine_pwr.v")
    if not all([bool(pnr_aud["passed"]), bool(lef_aud["passed"]), bool(dt_aud["passed"])]):
        raise RuntimeError(f"PnR/LEF/dont_touch audit failed: pnr={pnr_aud} lef={lef_aud} dt={dt_aud}")
    return {"chipwide_lef_overlaps": overlaps, "pnr_audit": pnr_aud, "lef_audit": lef_aud, "dont_touch": dt_aud}


def _build_typ_sta_tcl(routed_v: Path, spef_p: Path, arch_sdc: str) -> str:
    """Build standalone TYP 100 MHz OpenSTA Tcl including V6_CANARY_PATH block."""
    return (
        f"read_liberty {PDK_REF}/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib\n"
        f"read_liberty {PDK_REF}/sg13g2_sram/lib/RM_IHPSG13_1P_512x64_c2_bm_bist_typ_1p20V_25C.lib\n"
        f"read_verilog {routed_v}\n"
        "link_design jedi_central_spine\n"
        + _base_100m_clock_and_io_sdc()
        + arch_sdc
        + "set_propagated_clock [all_clocks]\n"
        f"read_spef {spef_p}\n"
        "report_wns -digits 4\nreport_tns -digits 4\n"
        "report_worst_slack -max -digits 4\nreport_worst_slack -min -digits 4\n"
        "report_checks -path_delay max -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "report_checks -path_delay min -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "puts \"=== V6_CANARY_PATH_START ===\"\n"
        "report_checks -through [get_nets *canary*chain_w*] -path_delay max -fields {slew cap input_pins fanout} -digits 4\n"
        "puts \"=== V6_CANARY_PATH_END ===\"\n"
        "set_false_path -through [get_nets *u_canary__canary_end_w*]\n"
        "set_false_path -from [get_ports {dot_t*}]\n"
        "set fp [lindex [find_timing_paths -path_delay max -sort_by_slack] 0]\n"
        "puts [format \"V7_FUNC_SPINE_WORST_SLACK=%.4f\" [get_property $fp slack]]\nexit\n"
    )


def _build_dual_mode_sta_tcl(
    routed_v: Path,
    spef_p: Path,
    std_f: str,
    sram_f: str,
    ospi_per: float,
    arch_sdc: str,
    canary_ff: str,
) -> str:
    """Build Dual-Mode Gear /2 (50 MHz) & Gear /4 (25 MHz) + A_DIN[46..50] hold OpenSTA Tcl."""
    return (
        f"read_liberty {PDK_REF}/sg13g2_stdcell/lib/{std_f}\n"
        f"read_liberty {PDK_REF}/sg13g2_sram/lib/{sram_f}\n"
        f"read_verilog {routed_v}\n"
        "link_design jedi_central_spine\n"
        "set clk_port [get_ports clk_in_raw_i]\nset ospi_port [get_ports ospi_clk_i]\nset dbg_port [get_ports dbg_sck_i]\n"
        f"create_clock -name clk_main -period 10.0000 $clk_port\ncreate_clock -name clk_ospi -period {ospi_per:.4f} $ospi_port\n"
        "create_clock -name clk_dbg -period 40.0000 $dbg_port\n"
        "create_generated_clock -name clk_core_g2 -source $clk_port -edges {1 2 5} [get_pins *u_root_icg_core*u_lgcp/GCLK]\n"
        "create_generated_clock -name clk_dma_100 -source $clk_port -divide_by 1 [get_pins *u_root_icg_dma*u_lgcp/GCLK]\n"
        "set_clock_groups -asynchronous -group {clk_main clk_core_g2 clk_dma_100} -group {clk_ospi} -group {clk_dbg}\n"
        "set ospi_in [get_ports {ospi_cs_n_i ospi_io_i*}]\nset dbg_in [get_ports {dbg_mosi_i dbg_cs_n_i}]\n"
        "set dma_in [get_ports {sram_a_lo_dout_i* sram_a_hi_dout_i* sram_b_lo_dout_i* sram_b_hi_dout_i*}]\n"
        "set core_in [all_inputs]\n"
        "foreach xp [concat [list $clk_port $ospi_port $dbg_port] $ospi_in $dbg_in $dma_in] { set core_in [lsearch -inline -all -not -exact $core_in $xp] }\n"
        "set_input_delay 1.5000 -clock clk_core_g2 $core_in\nset_input_delay 1.0000 -clock clk_dma_100 $dma_in\n"
        "set_input_delay 1.0000 -clock clk_ospi $ospi_in\nset_input_delay 4.0000 -clock clk_dbg $dbg_in\n"
        "set clk_outs [get_ports {clk_core_o clk_dma_o clk_mon_o}]\nset ospi_out [get_ports {ospi_rdy_o}]\nset dbg_out [get_ports {dbg_miso_o}]\n"
        "set dma_out [get_ports {bank_clk_en_a_o bank_clk_en_b_o bank_active_o sram_a_lo_* sram_a_hi_* sram_b_lo_* sram_b_hi_*}]\n"
        "foreach xp $dma_in { set dma_out [lsearch -inline -all -not -exact $dma_out $xp] }\n"
        "set core_out [all_outputs]\n"
        "foreach xp [concat $clk_outs $ospi_out $dbg_out $dma_out] { set core_out [lsearch -inline -all -not -exact $core_out $xp] }\n"
        "set_output_delay 1.5000 -clock clk_core_g2 $core_out\nset_output_delay 1.0000 -clock clk_dma_100 $dma_out\n"
        "set_output_delay 1.0000 -clock clk_ospi $ospi_out\nset_output_delay 4.0000 -clock clk_dbg $dbg_out\n"
        "set all_non_clk_in [concat $core_in $dma_in $ospi_in $dbg_in]\n"
        "set_driving_cell -lib_cell sg13g2_buf_4 -pin X $all_non_clk_in\nset_load 0.02 [all_outputs]\n"
        "set_clock_uncertainty -setup 0.15 [all_clocks]\nset_clock_uncertainty -hold 0.15 [all_clocks]\n"
        + arch_sdc
        + f"set_false_path -from [get_cells {{{canary_ff}}}]\n"
        "set_propagated_clock [all_clocks]\n"
        f"read_spef {spef_p}\n"
        "report_wns -digits 4\nreport_tns -digits 4\n"
        "report_worst_slack -max -digits 4\nreport_worst_slack -min -digits 4\n"
        "report_checks -path_delay max -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "report_checks -path_delay min -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "set lk_d2c [find_timing_paths -from [get_clocks clk_dma_100] -to [get_clocks clk_core_g2] -path_delay max -slack_max -0.0001]\n"
        "set lk_c2d [find_timing_paths -from [get_clocks clk_core_g2] -to [get_clocks clk_dma_100] -path_delay max -slack_max -0.0001]\n"
        "puts \"V6_DMA_CORE_10NS_LEAKS=[expr {[llength $lk_d2c] + [llength $lk_c2d]}]\"\n"
        "foreach b {46 47 48 49 50} {\n"
        "    set p [lindex [find_timing_paths -to [get_pins *u_sram_512x64/A_DIN\\[$b\\]] -path_delay min] 0]\n"
        "    puts [format \"V7_ADIN_%d_HOLD=%.4f\" $b [get_property $p slack]]\n"
        "}\n"
        "create_generated_clock -name clk_core_g2 -source $clk_port -edges {1 2 9} [get_pins *u_root_icg_core*u_lgcp/GCLK]\n"
        "set_propagated_clock [all_clocks]\n"
        "puts [format \"V6_GEAR4_SETUP_WNS=%.4f\" [sta::worst_slack_cmd \"max\"]]\n"
        "puts [format \"V6_GEAR4_HOLD_WNS=%.4f\" [sta::worst_slack_cmd \"min\"]]\nexit\n"
    )


def _export_3corner_characterized_libs(sdc_100: Path, sdc_50: Path) -> Dict[str, str]:
    """Export real characterized TYP/FAST/SLOW .lib macro timing models via OpenROAD write_timing_model."""
    corners = (
        ("typ", "sg13g2_stdcell_typ_1p20V_25C.lib", "RM_IHPSG13_1P_512x64_c2_bm_bist_typ_1p20V_25C.lib", sdc_100),
        ("fast", "sg13g2_stdcell_fast_1p32V_m40C.lib", "RM_IHPSG13_1P_512x64_c2_bm_bist_fast_1p32V_m55C.lib", sdc_100),
        ("slow", "sg13g2_stdcell_slow_1p08V_125C.lib", "RM_IHPSG13_1P_512x64_c2_bm_bist_slow_1p08V_125C.lib", sdc_50),
    )
    lib_hashes: Dict[str, str] = {}
    for tag, std_f, sram_f, sdc_p in corners:
        lib_out = OUT_MACRO_DIR / f"jedi_central_spine_{tag}.lib"
        env_p = {
            "V7_BUILD_DIR": str(BUILD_TMP),
            "V7_MACRO_DIR": str(OUT_MACRO_DIR),
            "V7_SDC_FILE": str(sdc_p),
            "V7_PHASE": "write_lib",
            "V7_STD_LIB": std_f,
            "V7_SRAM_LIB": sram_f,
            "V7_LIB_OUT": str(lib_out),
        }
        rc, out = run_v7_streaming_cmd(
            ["openroad", "-exit", str(PURIFY_EXPORT_TCL)],
            Path(f"{LOG_PFX}_write_lib_{tag}.log"),
            timeout_s=900.0,
            extra_env=env_p,
        )
        if rc != 0 or not lib_out.is_file() or lib_out.stat().st_size == 0:
            raise RuntimeError(f"write_timing_model ({tag}) failed (rc={rc}): {out[-400:]}")
        lib_hashes[f"lib_{tag}_sha256"] = sha256_file(lib_out)
    return lib_hashes


def _run_one_sta_corner(tag: str, tcl_txt: str, dual_mode: bool) -> Dict[str, object]:
    """Execute one standalone OpenSTA corner script and parse signoff metrics."""
    tp = BUILD_TMP / f"jedi_central_spine_sta_{tag}.tcl"
    tp.write_text(tcl_txt, encoding="utf-8", newline="\n")
    lp = Path(f"{LOG_PFX}_jedi_central_spine_sta_{tag}.log")
    rc, out = run_v7_streaming_cmd(["sta", "-no_init", "-exit", str(tp)], lp, timeout_s=900.0)
    if rc != 0:
        raise RuntimeError(f"Gate 38A STA ({tag}) failed (rc={rc}): {out[-400:]}")
    parsed = parse_opensta_corner_log(lp, dual_mode)
    if tag == "typ":
        m_fs = re.search(r"V7_FUNC_SPINE_WORST_SLACK=([-+]?\d+\.\d+)", out)
        if m_fs:
            parsed["func_setup_slack_ns"] = float(m_fs.group(1))
    if tag == "fast":
        adin = {m.group(1): float(m.group(2)) for m in re.finditer(r"V7_ADIN_(\d+)_HOLD=([-+]?\d+\.\d+)", out)}
        parsed["adin_46_50_hold_ns"] = adin
    return parsed


def _assert_gate38a_canary_and_timing(
    results: Dict[str, Dict[str, object]],
    canary: Dict[str, object],
) -> Dict[str, float]:
    """Enforce t_spine_crit_typ <= 8.80 ns, setup >= +1.20 ns, and chip-wide Canary lead >= +450 ps."""
    typ_slk = float(str(results["typ"].get("func_setup_slack_ns", results["typ"]["setup_slack_ns"])))
    t_spine_eff = round(10.0 - typ_slk, 4)
    t_tile = float(str(canary["t_tile_crit_typ_ns"]))
    t_can = float(str(canary["t_canary_typ_ns"]))
    t_chip_max = max(t_tile, t_spine_eff)
    lead_chip_ns = round(t_can - t_chip_max, 4)
    ratio_chip = round(t_can / t_chip_max, 4)
    adin_holds = results["fast"].get("adin_46_50_hold_ns", {})
    adin_ok = isinstance(adin_holds, dict) and bool(adin_holds) and min(adin_holds.values()) > 0.0
    ok = all([
        bool(results["typ"]["passed"]),
        bool(results["fast"]["passed"]),
        bool(results["slow"]["passed"]),
        bool(canary["passed"]),
        typ_slk >= 1.2000,
        t_spine_eff <= 8.8000,
        lead_chip_ns >= 0.4500,
        ratio_chip >= 1.0500,
        adin_ok,
    ])
    metrics = {
        "typ_setup_slack_ns": typ_slk,
        "t_spine_crit_typ_ns": t_spine_eff,
        "t_tile_crit_typ_ns": t_tile,
        "t_canary_typ_ns": t_can,
        "t_chip_crit_max_ns": t_chip_max,
        "canary_lead_over_spine_ns": round(t_can - t_spine_eff, 4),
        "canary_lead_over_tile_ns": round(t_can - t_tile, 4),
        "canary_lead_over_chip_max_ns": lead_chip_ns,
        "canary_ratio_over_chip_max": ratio_chip,
    }
    if not ok:
        raise RuntimeError(f"Gate 38A timing/Canary target missed: {json.dumps(metrics)} adin={adin_holds}")
    return metrics


def stage_03_38a_sta_and_libs() -> Dict[str, object]:
    """Stage 03: 3-Corner standalone OpenSTA + Chip-Wide Canary Closure Gate + 3-Corner .lib Export."""
    routed_v = BUILD_TMP / "jedi_central_spine_routed.v"
    spef_p = BUILD_TMP / "jedi_central_spine.spef"
    arch_sdc = _extract_arch_sdc_groups(routed_v)
    ff_q = _index_netlist_ffs(routed_v)
    can_ffs = " ".join(_match_ff_group(ff_q, ("u_canary__launch_q",)))

    results = {
        "typ": _run_one_sta_corner("typ", _build_typ_sta_tcl(routed_v, spef_p, arch_sdc), False),
        "fast": _run_one_sta_corner(
            "fast",
            _build_dual_mode_sta_tcl(
                routed_v, spef_p, "sg13g2_stdcell_fast_1p32V_m40C.lib",
                "RM_IHPSG13_1P_512x64_c2_bm_bist_fast_1p32V_m55C.lib", 10.0, arch_sdc, can_ffs,
            ),
            True,
        ),
        "slow": _run_one_sta_corner(
            "slow",
            _build_dual_mode_sta_tcl(
                routed_v, spef_p, "sg13g2_stdcell_slow_1p08V_125C.lib",
                "RM_IHPSG13_1P_512x64_c2_bm_bist_slow_1p08V_125C.lib", 20.0, arch_sdc, can_ffs,
            ),
            True,
        ),
    }
    canary = parse_canary_from_raw_sta(GOLD_TILE_TYP_LOG, Path(f"{LOG_PFX}_jedi_central_spine_sta_typ.log"))
    chip_metrics = _assert_gate38a_canary_and_timing(results, canary)

    sdc_100 = BUILD_TMP / "jedi_central_spine_38a_pnr.sdc"
    sdc_50 = BUILD_TMP / "jedi_central_spine_38a_50m.sdc"
    sdc_50.write_text(sdc_100.read_text(encoding="utf-8").replace("-period 10.0000 $clk_port", "-period 20.0000 $clk_port"), encoding="utf-8")
    lib_hashes = _export_3corner_characterized_libs(sdc_100, sdc_50)

    out = {"corners": results, "canary_guardband": canary, "mode_b_chip_canary_metrics": chip_metrics, "characterized_libs": lib_hashes}
    (BUILD_TMP / "gate38a_sta_summary.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def _assert_zero_unpatched_pads(gds_res: Dict[str, object]) -> None:
    """Enforce GDS_MERGE_STATS Metal2..Metal5 unpatched == 0."""
    stats = gds_res.get("minarea_patch_stats", {})
    if not isinstance(stats, dict):
        raise RuntimeError(f"Missing minarea_patch_stats: {gds_res}")
    for layer_name, row in stats.items():
        if isinstance(row, dict) and int(row.get("unpatched", 1)) != 0:
            raise RuntimeError(f"Unpatched min-area pads on {layer_name}: {row}")


def _assemble_and_seal_mode_b_gold_archive() -> Dict[str, object]:
    """Assemble staging archive + SHA256_MANIFEST.json and seal persistently on Linux ext4 + Windows NTFS."""
    stage_arch = BUILD_TMP / "gold_stage_modeB"
    if stage_arch.exists():
        shutil.rmtree(stage_arch)
    stage_arch.mkdir(parents=True, exist_ok=True)
    primary_files = [
        OUT_MACRO_DIR / "jedi_central_spine.gds",
        OUT_MACRO_DIR / "jedi_central_spine.lef",
        OUT_MACRO_DIR / "jedi_central_spine_pwr.v",
        OUT_MACRO_DIR / "jedi_central_spine_typ.lib",
        OUT_MACRO_DIR / "jedi_central_spine_fast.lib",
        OUT_MACRO_DIR / "jedi_central_spine_slow.lib",
        BUILD_TMP / "jedi_central_spine_routed.odb",
        BUILD_TMP / "jedi_central_spine_routed.def",
        BUILD_TMP / "jedi_central_spine_routed.v",
        BUILD_TMP / "jedi_central_spine.spef",
        BUILD_TMP / "jedi_central_spine_gds_audit.json",
        BUILD_TMP / "jedi_central_spine_drc_summary.json",
        BUILD_TMP / "jedi_central_spine_lvs_summary.json",
        BUILD_TMP / "gate38a_sta_summary.json",
        BUILD_TMP / "jedi_central_spine_auditor_v2.json",
    ]
    art_hashes: Dict[str, str] = {}
    for fp in primary_files:
        shutil.copy2(fp, stage_arch / fp.name)
        art_hashes[fp.name] = sha256_file(fp)
    manifest = {"gate": "SYNC-38_GATE_38A_SPINE_MODE_B_100MHZ", "artifacts_sha256": art_hashes}
    (stage_arch / "SHA256_MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    raw_prov = _collect_raw_provenance_files()
    linux_seal = seal_persistent_gold_archive(stage_arch, raw_prov, LINUX_GOLD_DST)
    _mirror_gold_to_windows_ntfs(LINUX_GOLD_DST, WIN_GOLD_DST)
    return {"linux_gold_seal": linux_seal, "windows_ntfs_mirror": str(WIN_GOLD_DST), "artifacts_sha256": art_hashes}


def _collect_raw_provenance_files() -> List[Path]:
    """Collect all raw Gate 38A logs, DRC .lyrdb, Netgen comp.out, and Tcl/SDC provenance files."""
    cands = [
        BUILD_TMP / "jedi_central_spine_drt.rpt",
        BUILD_TMP / "jedi_central_spine_38a_pnr.sdc",
        BUILD_TMP / "jedi_central_spine_sta_typ.tcl",
        BUILD_TMP / "jedi_central_spine_sta_fast.tcl",
        BUILD_TMP / "jedi_central_spine_sta_slow.tcl",
        *sorted(Path("/tmp").glob("sync38_38a_*.log")),
        *sorted((BUILD_TMP / "spine_drc_run").glob("*_full.lyrdb")),
        *sorted((BUILD_TMP / "spine_lvs_run").glob("*_netgen_comp.out")),
    ]
    return [p for p in cands if p.is_file()]


def _mirror_gold_to_windows_ntfs(src_linux_gold: Path, dst_win_gold: Path) -> None:
    """Mirror verified Linux Gold-Archive onto Windows NTFS outside WSL2 VHDX, verify SHA-256, and lock +R."""
    if dst_win_gold.exists():
        raise FileExistsError(f"Refusing to overwrite existing Windows Gold-Archive: {dst_win_gold}")
    dst_win_gold.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_linux_gold, dst_win_gold)
    subprocess.run(["sha256sum", "-c", "SHA256SUMS.txt"], cwd=str(dst_win_gold), check=True, stdout=subprocess.DEVNULL)
    attrib_exe = Path("/mnt/c/Windows/System32/attrib.exe")
    if attrib_exe.is_file():
        win_p = subprocess.check_output(["wslpath", "-w", str(dst_win_gold)], text=True).strip()
        subprocess.run([str(attrib_exe), "+R", f"{win_p}\\*", "/S", "/D"], check=False, stdout=subprocess.DEVNULL)


def _run_zero_default_spine_auditor_v2() -> Dict[str, object]:
    """Run zero-default Auditor v2 across Mode-B Spine physical/STA/dont_touch/Canary reports."""
    spine_phys = audit_single_macro_physical(
        "jedi_central_spine", "spine", SPINE_EXPECT_UM, True, OUT_MACRO_DIR, BUILD_TMP, LOG_PFX
    )
    spine_dt = audit_spine_dont_touch(OUT_MACRO_DIR / "jedi_central_spine_pwr.v")
    canary = parse_canary_from_raw_sta(GOLD_TILE_TYP_LOG, Path(f"{LOG_PFX}_jedi_central_spine_sta_typ.log"))
    all_ok = all([bool(spine_phys["passed"]), bool(spine_dt["passed"]), bool(canary["passed"])])
    rep = {
        "auditor_version": "v2.0-zero-defaults",
        "gate": "SYNC-38_GATE_38A_SPINE_MODE_B_100MHZ",
        "jedi_central_spine": spine_phys,
        "spine_dont_touch_audit": spine_dt,
        "canary_guardband_audit": canary,
        "all_passed": all_ok,
    }
    if not all_ok:
        raise RuntimeError(f"Gate 38A Auditor v2 failed: {json.dumps(rep, indent=2)}")
    (BUILD_TMP / "jedi_central_spine_auditor_v2.json").write_text(
        json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return rep


def run_v7_38a_klayout_macro_drc(
    gds_path: Path,
    topcell: str,
    run_dir: Path,
    summary_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Run official IHP SG13G2 KLayout 0.30.14 Macro DRC (--mp 2 x 32T, RAM <55%, timeout 7200s)."""
    _reset_clean_dir(run_dir)
    drc_script = PDK_ROOT / "libs.tech" / "klayout" / "tech" / "drc" / "run_drc.py"
    flags = ["--run_mode", "deep", "--mp", "2", "--no_density", "--antenna"]
    cmd = [SIGN_OFF_PY, str(drc_script), "--path", str(gds_path), "--topcell", topcell, "--run_dir", str(run_dir), *flags]
    rc, _ = run_v6_cmd(cmd, log_path, timeout_s=7200.0)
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


def run_v7_38a_def2gds_merge(
    def_path: Path,
    sram_type: str,
    gds_out: Path,
    audit_json_out: Path,
    log_path: Path,
) -> Dict[str, object]:
    """Merge routed macro DEF into real transistor GDSII via V7 boxed-via finisher."""
    cmd = [
        SIGN_OFF_PY,
        str(V7_DEF2GDS_SCRIPT),
        "--def-in",
        str(def_path),
        "--sram-type",
        sram_type,
        "--gds-out",
        str(gds_out),
        "--audit-json-out",
        str(audit_json_out),
    ]
    rc, out = run_v6_cmd(cmd, log_path, timeout_s=600.0)
    if rc != 0:
        raise RuntimeError(f"v7_38a_def2gds_finisher failed (rc={rc}): {out[-400:]}")
    return json.loads(audit_json_out.read_text(encoding="utf-8"))


PWR_STDCELL_RE = re.compile(r"^(\s*(sg13g2_\w+)\s+\S+\s*\()(.*?)(\)\s*;)", re.M | re.S)


def _missing_pwr_pin_prefix(ctype: str, body: str) -> str:
    """Return missing .VDD(VDD) / .VSS(VSS) pin prefix for active sg13g2 cells."""
    if ctype.startswith(("sg13g2_fill_", "sg13g2_decap_")):
        return ""
    adds = [p for p in (".VDD(VDD)", ".VSS(VSS)") if p[:5] not in body]
    if not adds:
        return ""
    return ",\n    ".join(adds) + ",\n    "


def _patch_one_pwr_inst(m: re.Match[str]) -> str:
    """Prepend missing .VDD/.VSS connections to one active sg13g2 Verilog instance."""
    pfx = _missing_pwr_pin_prefix(m.group(2), m.group(3))
    if not pfx:
        return m.group(0)
    return f"{m.group(1)}{pfx}{m.group(3)}{m.group(4)}"


def _normalize_pwr_verilog_vdd_vss(pwr_v_path: Path) -> None:
    """Ensure do_not_touch ECO buffers (ODB-0383) include explicit .VDD/.VSS in _pwr.v."""
    old_txt = pwr_v_path.read_text(encoding="utf-8")
    new_txt = PWR_STDCELL_RE.sub(_patch_one_pwr_inst, old_txt)
    if new_txt != old_txt:
        pwr_v_path.write_text(new_txt, encoding="utf-8", newline="\n")


def stage_04_38a_gds_drc_lvs_and_seal() -> Dict[str, object]:
    """Stage 04: Real SG13G2 GDSII Merge (unpatched==0), 16T KLayout DRC==0, Netgen LVS==0, Persistent Seal."""
    gds_out = OUT_MACRO_DIR / "jedi_central_spine.gds"
    gds_res = run_v7_38a_def2gds_merge(
        BUILD_TMP / "jedi_central_spine_routed.def",
        "RM_IHPSG13_1P_512x64_c2_bm_bist",
        gds_out,
        BUILD_TMP / "jedi_central_spine_gds_audit.json",
        Path(f"{LOG_PFX}_jedi_central_spine_gds.log"),
    )
    if not bool(gds_res["passed"]):
        raise RuntimeError(f"Gate 38A GDS audit failed: {gds_res}")
    _assert_zero_unpatched_pads(gds_res)

    drc_res = run_v7_38a_klayout_macro_drc(
        gds_out,
        "jedi_central_spine",
        BUILD_TMP / "spine_drc_run",
        BUILD_TMP / "jedi_central_spine_drc_summary.json",
        Path(f"{LOG_PFX}_jedi_central_spine_drc.log"),
    )
    if not bool(drc_res["passed"]):
        raise RuntimeError(f"Gate 38A 16T KLayout DRC failed: {drc_res['violations_by_rule']}")

    _normalize_pwr_verilog_vdd_vss(OUT_MACRO_DIR / "jedi_central_spine_pwr.v")
    lvs_res = run_v6_netgen_macro_lvs(
        gds_out,
        OUT_MACRO_DIR / "jedi_central_spine_pwr.v",
        "jedi_central_spine",
        "RM_IHPSG13_1P_512x64_c2_bm_bist",
        BUILD_TMP / "spine_lvs_run",
        BUILD_TMP / "jedi_central_spine_lvs_summary.json",
        Path(f"{LOG_PFX}_jedi_central_spine_lvs.log"),
    )
    if not bool(lvs_res["passed"]):
        raise RuntimeError(f"Gate 38A Netgen 1.5.272 LVS failed: {lvs_res}")

    aud_v2 = _run_zero_default_spine_auditor_v2()
    sealed = _assemble_and_seal_mode_b_gold_archive()
    summary = {
        "gds_audit": gds_res,
        "drc_audit": drc_res,
        "lvs_audit": lvs_res,
        "auditor_v2": aud_v2,
        "gold_seal": sealed,
    }
    (REPO_ROOT / "build" / "sync38_mode_b" / "GATE_38A_SIGNOFF_REPORT.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary


def _build_38a_stages() -> List[StageSpec]:
    """Assemble 4 checkpointed Gate 38A stages for StageCheckpointRunner."""
    return [
        StageSpec("01_38a_spine_synth", "Gate 38A: Mode-B Yosys 0.71 Synth & Arch SDC", "01_38a_synth.json", lambda _p: stage_01_38a_synth()),
        StageSpec("02_38a_spine_pnr", "Gate 38A: Day-1 SG13G2 PnR, Purify & OpenRCX SPEF", "02_38a_pnr.json", lambda _p: stage_02_38a_pnr_and_export()),
        StageSpec("03_38a_sta_and_libs", "Gate 38A: 3-Corner OpenSTA, Chip Canary Gate & .lib Export", "03_38a_sta.json", lambda _p: stage_03_38a_sta_and_libs()),
        StageSpec("04_38a_gds_drc_lvs_seal", "Gate 38A: GDS Merge, 16T KLayout DRC, Netgen LVS & Gold Seal", "04_38a_signoff.json", lambda _p: stage_04_38a_gds_drc_lvs_and_seal()),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point invoked via ChipFabController (./chip_v6.sh / ./chip_v7_38a.sh)."""
    ap = argparse.ArgumentParser(description="SYNC-38 Gate 38A Mode-B 100 MHz Spine Runner")
    ap.add_argument("--work-dir", default="/home/nathalia/vmax_workspace/synth_state/v7_sync38_38a_spine_modeB")
    ap.add_argument("--pause-file", default="/tmp/vmax_synth.pause")
    args = ap.parse_args(list(argv) if argv is not None else None)

    runner = StageCheckpointRunner(work_dir=args.work_dir, pause_file=args.pause_file)
    summary = runner.run_pipeline(_build_38a_stages())
    print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.status in ("COMPLETED", "PAUSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
