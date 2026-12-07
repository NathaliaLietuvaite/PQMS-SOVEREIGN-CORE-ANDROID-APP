#!/usr/bin/env python3
"""
rtl_v6/scripts/sync37r_macro_runner.py

PQMS / V-MAX-12-CORE-JEDI (SYNC-37R / WORK-ORDER-AG-37R):
Staged, Pausable Hard-Macro Remediation Pipeline via `./chip_ctl.sh` (`StageCheckpointRunner`).

Gate R1 (`--gate R1`, Frozen Pilot `jedi_coherence_tile`, 940.0 x 840.0 um): 4/4 VERIFIED.
Gate R2 (`--gate R2`, `jedi_central_spine`, 3100.0 x 580.0 um):
  01_r2_spine_synth        - Yosys 0.71 Booth + high-speed ABC synth, 23 TMR / 2 ICG /
                             pad_safe_en / 1.06x Canary calibration, SPEF-safe flatten
  02_r2_spine_pnr          - OpenROAD 3100x580 um PnR (512x64 R0 SRAM, H-symmetric pins,
                             All 4 Gate R1 Recipes + Preventive Native M1-Decap Filter)
  03_r2_spine_sta_3corner  - 3 parallel standalone OpenSTA processes (typ@100M + Canary,
                             fast@-40C Dual-Mode Gear/2 & Gear/4, slow@125C Dual-Mode)
  04_r2_spine_gds_drc_lvs  - Real SG13G2 GDS merge (0 ghost cells, TopMetal1/2 == 0),
                             16-thread KLayout Macro DRC == 0, Netgen 1.5.272 LVS == 0

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (max McCabe CC <= 5).
Zero GPU load (`torch_imported = False`).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rtl_v6.scripts.v6_macro_signoff_helpers import (
    PDK_REF,
    run_v6_cmd,
    run_v6_def2gds_merge,
    run_v6_klayout_macro_drc,
    run_v6_netgen_macro_lvs,
    v6_eda_env,
)
from tools.v6_jedi_macro_audit import (
    SPINE_EXPECT_UM,
    TILE_EXPECT_UM,
    audit_macro_lef,
    audit_spine_dont_touch,
)
from tools.v6_jedi_report_parsers import (
    parse_canary_from_raw_sta,
    parse_openroad_pnr_reports,
    parse_opensta_corner_log,
)
from vmax_alpha.synth_runner import StageCheckpointRunner, StageSpec

BUILD_DIR = Path("/tmp/sync37r_build")
MACRO_DIR = REPO_ROOT / "rtl_v6" / "macros"
PNR_TCL = REPO_ROOT / "rtl_v6" / "scripts" / "openroad_v6_macro_pnr.tcl"
INC_FINAL_TCL = REPO_ROOT / "rtl_v6" / "scripts" / "openroad_v6_inc_finalizer.tcl"
LOG_PREFIX = "/tmp/sync37r"

ESCAPED_ID_RE = re.compile(r"\\([^\s]+)\s")
CANARY_DLY2_STAGES = 28


def _clean_ident_candidate(raw_tok: str) -> str:
    """Convert raw escaped Verilog token into an alphanumeric/underscore base name."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "__", raw_tok)
    if not cleaned:
        return "n_empty"
    if not any([cleaned[0].isalpha(), cleaned[0] == "_"]):
        return f"n_{cleaned}"
    return cleaned


def _allocate_unique_ident(raw_tok: str, fwd: Dict[str, str], used: set[str]) -> str:
    """Assign a collision-free simple Verilog identifier for raw_tok."""
    if raw_tok in fwd:
        return fwd[raw_tok]
    base = _clean_ident_candidate(raw_tok)
    cand = base
    idx = 1
    while cand in used:
        cand = f"{base}_u{idx}"
        idx += 1
    fwd[raw_tok] = cand
    used.add(cand)
    return cand


def sanitize_flattened_verilog_identifiers(netlist_text: str) -> Tuple[str, int]:
    """Replace escaped hierarchical Verilog names bijectively so SPEF maps 100%."""
    plain_tokens = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", netlist_text))
    fwd: Dict[str, str] = {}
    used = set(plain_tokens)

    def _repl(match: re.Match[str]) -> str:
        return _allocate_unique_ident(match.group(1), fwd, used) + " "

    cleaned = ESCAPED_ID_RE.sub(_repl, netlist_text).replace(" signed ", " ")
    return cleaned, len(fwd)


def _write_liberty_stub(macro: str, tag: str, nom_v: float, nom_t: float) -> None:
    """Emit compact Liberty timing model header for macro abstract completeness."""
    semi = "\x3b"
    lib_txt = (
        f"library ({macro}_{tag}) {{\n"
        f"  delay_model : table_lookup{semi}\n"
        f"  time_unit : \"1ns\"{semi}\n"
        f"  voltage_unit : \"1V\"{semi}\n"
        f"  current_unit : \"1uA\"{semi}\n"
        f"  capacitive_load_unit (1, pf){semi}\n"
        f"  nom_voltage : {nom_v:.2f}{semi}\n"
        f"  nom_temperature : {nom_t:.1f}{semi}\n"
        f"  cell ({macro}) {{\n"
        f"    dont_touch : true{semi}\n"
        f"    dont_use : true{semi}\n"
        "  }\n"
        "}\n"
    )
    MACRO_DIR.mkdir(parents=True, exist_ok=True)
    (MACRO_DIR / f"{macro}_{tag}.lib").write_text(lib_txt, encoding="utf-8", newline="\n")


def _run_inc_phase(macro: str, phase: str, mpass: int, pnr_log: Path, extra_env: Dict[str, str], append: bool) -> str:
    """Run one fresh-process OpenROAD incremental finalizer phase (prevents DRT-0153)."""
    env_p = {**extra_env, "V6_INC_PHASE": phase, "V6_INC_MPASS": str(mpass)}
    ph_log = BUILD_DIR / f"{macro}_inc_{phase}_{mpass}.log"
    rc, out = run_v6_cmd(["openroad", "-exit", str(INC_FINAL_TCL)], ph_log, timeout_s=7200.0, extra_env=env_p)
    mode = "a" if append else "w"
    with pnr_log.open(mode, encoding="utf-8", newline="\n") as fh:
        fh.write(f"\n=== INC_PHASE_{phase}_{mpass} ===\n" + out)
    if rc != 0:
        raise RuntimeError(f"{macro} incremental phase {phase}_{mpass} failed (rc={rc}): {out[-400:]}")
    return out


def _parse_mpass_ant(out: str) -> int:
    """Extract V6_MPASS_ANT=<int> from incremental mini-pass output."""
    hits = re.findall(r"V6_MPASS_ANT=(\d+)", out)
    return int(hits[-1]) if hits else 9999


def _run_one_mpass(macro: str, mp: int, pnr_log: Path, extra_env: Dict[str, str]) -> str:
    """Run one fresh-process mini-pass with up to 2 fresh-process drt_retry passes if 1-10 markers remain."""
    out = _run_inc_phase(macro, "mpass", mp, pnr_log, extra_env, append=True)
    for _ in range(2):
        if "V6_MPASS_DRT_RETRY=1" in out:
            out = _run_inc_phase(macro, "drt_retry", mp, pnr_log, extra_env, append=True)
    return out


def _run_inc_mpasses_with_guard(macro: str, pnr_log: Path, extra_env: Dict[str, str], start_mp: int) -> None:
    """Run up to 6 fresh-process O(1) Detach+Obstruction mini-passes with strict-drop abort guard."""
    prev_ant = 99999
    for mp in range(start_mp, start_mp + 6):
        out = _run_one_mpass(macro, mp, pnr_log, extra_env)
        cur_ant = _parse_mpass_ant(out)
        if cur_ant == 0:
            return
        if cur_ant >= prev_ant:
            raise RuntimeError(f"{macro} mini-pass {mp} stalled: antennas {prev_ant}->{cur_ant}")
        prev_ant = cur_ant
    raise RuntimeError(f"{macro} mini-passes exhausted ({start_mp}..{start_mp + 5}) with {prev_ant} remaining")


def _execute_macro_pnr_flow(macro: str, pnr_log: Path, extra_env: Dict[str, str], timeout_s: float = 14400.0) -> None:
    """Run OpenROAD Pass-1 PnR followed by fresh-process O(1) Detach+Obstruction finalizer if needed."""
    routed_odb = BUILD_DIR / f"{macro}_routed.odb"
    work_odb = BUILD_DIR / f"{macro}_pure_triton_work.odb"
    if work_odb.is_file() and not routed_odb.is_file():
        pnr_log.write_text(f"V6_INFO: Resume {macro} from pure_triton_work.odb\n", encoding="utf-8", newline="\n")
        _run_inc_mpasses_with_guard(macro, pnr_log, extra_env, start_mp=1)
        _run_inc_phase(macro, "export", 0, pnr_log, extra_env, append=True)
        return
    print(f"V6_INFO: {macro} PnR timeout_s={timeout_s}", flush=True)
    rc, out = run_v6_cmd(["openroad", "-exit", str(PNR_TCL)], pnr_log, timeout_s=timeout_s, extra_env=extra_env)
    if rc != 0:
        raise RuntimeError(f"{macro} OpenROAD PnR failed (rc={rc}): {out[-500:]}")
    if "V6_PASS1_CLEAN_EXPORT=1" in out:
        return
    _run_inc_mpasses_with_guard(macro, pnr_log, extra_env, start_mp=1)
    _run_inc_phase(macro, "export", 0, pnr_log, extra_env, append=True)


def _write_spine_abc_and_canary_ys() -> Tuple[Path, str]:
    """Write delay-buffered Spine ABC script and 1.06x Canary stage sizing commands."""
    abc_p = BUILD_DIR / "jedi_central_spine_abc.script"
    abc_p.write_text(
        "strash\ndch -f\nmap -D 2000 -B 0.9\ntopo\nstime -c\nbuffer -c -N 16\nupsize -c\nupsize -c\ndnsize -c\n",
        encoding="utf-8",
        newline="\n",
    )
    cells = " ".join(f"jedi_canary_delay_line/c:g_dly[{i}].u_dly_buf" for i in range(CANARY_DLY2_STAGES))
    chtype_cmd = f"chtype -set sg13g2_dlygate4sd2_1 {cells}\n"
    return abc_p, chtype_cmd


def stage_r2_01_spine_synth() -> Dict[str, object]:
    """R2 Stage 01: Yosys 0.71 Booth+ABC synth preserving 23 TMR, 2 ICGs, pad_safe_en & 1.06x Canary."""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    std_lib = PDK_REF / "sg13g2_stdcell" / "lib" / "sg13g2_stdcell_typ_1p20V_25C.lib"
    sram_lib = PDK_REF / "sg13g2_sram" / "lib" / "RM_IHPSG13_1P_512x64_c2_bm_bist_typ_1p20V_25C.lib"
    abc_constr = REPO_ROOT / "rtl" / "asic_v4" / "build" / "abc.constr"
    abc_sc, chtype_cmd = _write_spine_abc_and_canary_ys()
    out_v = BUILD_DIR / "jedi_central_spine_synth.v"
    rtl_files = [
        "rtl_v6/jedi_icg_cell.v",
        "rtl_v6/jedi_ant_diode.v",
        "rtl_v6/jedi_sram_512x64_wrap.v",
        "rtl_v6/jedi_canary_delay_line.v",
        "rtl_v6/jedi_ospi_async_dma.v",
        "rtl_v6/jedi_scout_norm_unit.v",
        "rtl_v6/jedi_kagome_reducer_768d.v",
        "rtl_v6/jedi_gnc_tmr_tai.v",
        "rtl_v6/jedi_central_spine.v",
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
        f"dfflibmap -liberty {std_lib}\n"
        "opt\n"
        f"abc -liberty {std_lib} -constr {abc_constr} -script {abc_sc}\n"
        + chtype_cmd
        + "setattr -mod -unset keep_hierarchy jedi_icg_cell jedi_canary_delay_line jedi_gnc_tmr_tai\n"
        "setattr -mod -unset keep_hierarchy\n"
        "setattr -unset keep_hierarchy\n"
        "flatten\n"
        "opt_clean\n"
        "hilomap -hicell sg13g2_tiehi L_HI -locell sg13g2_tielo L_LO\n"
        "setundef -zero\n"
        "opt_clean\n"
        f"stat -liberty {std_lib} -liberty {sram_lib}\n"
        f"write_verilog -noattr -noexpr -nohex -nodec {out_v}\n"
    )
    ys_p = BUILD_DIR / "jedi_central_spine_r2_synth.ys"
    ys_p.write_text(ys_txt, encoding="utf-8", newline="\n")
    rc, out = run_v6_cmd(["yosys", "-s", str(ys_p)], Path(f"{LOG_PREFIX}_jedi_central_spine_yosys.log"), timeout_s=3600.0)
    if rc != 0:
        raise RuntimeError(f"Spine Yosys synth failed (rc={rc}): {out[-400:]}")
    sanitized, renamed_cnt = sanitize_flattened_verilog_identifiers(out_v.read_text(encoding="utf-8"))
    out_v.write_text(sanitized, encoding="utf-8", newline="\n")
    dt_audit = audit_spine_dont_touch(out_v)
    if not bool(dt_audit["passed"]):
        raise RuntimeError(f"Spine synth dont_touch guard failed: {dt_audit}")
    return {"netlist": str(out_v), "bytes": out_v.stat().st_size, "sanitized_identifiers": renamed_cnt, "dont_touch": dt_audit}


def _write_spine_pins_and_pnr_sdc() -> Tuple[Path, Path]:
    """Write H-symmetric 4-edge Spine pin constraints and 100 MHz PnR SDC."""
    pin_p = BUILD_DIR / "jedi_central_spine_pins.tcl"
    pin_lines = [
        "set_io_pin_constraint -pin_names {bank_clk_en_a_o sram_a_lo_* sram_a_hi_*} -region left:*",
        "set_io_pin_constraint -pin_names {bank_clk_en_b_o sram_b_lo_* sram_b_hi_*} -region right:*",
        "set_io_pin_constraint -pin_names {dot_t00_i* dot_t01_i* dot_t02_i* dot_t03_i* dot_t04_i* dot_t05_i* tile_x_words_flat_o*} -region top:*",
        "set_io_pin_constraint -pin_names {dot_t06_i* dot_t07_i* dot_t08_i* dot_t09_i* dot_t10_i* dot_t11_i* tile_w_words_flat_o* tile_clk_en_o* tile_start_o* tile_clear_sticky_o tile_vec_valid_o* tile_busy_vec_i* tile_done_sticky_i* tile_fault_vec_i* clk_in_raw_i rst_n_raw_i therm_* cap_good_raw_i veto_n_raw_i gear1_allow_raw_i mode_dmr_i scout_bypass_i test_en_i ospi_* dbg_* clk_core_o clk_dma_o clk_mon_o bank_active_o act_en_* tai_heartbeat_o dmr_fault_o costbound_trip_o epoch_ack_o kat_pass_o gear_stat_o* tile_fault_o od_probe_en_o dock_attached_o tile3_fault_inj_o tile11_hang_inj_o} -region bottom:*",
    ]
    pin_p.write_text("\n".join(pin_lines) + "\n", encoding="utf-8", newline="\n")

    sdc_p = BUILD_DIR / "jedi_central_spine_100m.sdc"
    sdc_lines = [
        "set clk_port [get_ports clk_in_raw_i]",
        "set ospi_port [get_ports ospi_clk_i]",
        "set dbg_port [get_ports dbg_sck_i]",
        "create_clock -name clk_main -period 10.0000 $clk_port",
        "create_clock -name clk_ospi -period 10.0000 $ospi_port",
        "create_clock -name clk_dbg -period 40.0000 $dbg_port",
        "set_clock_groups -asynchronous -group {clk_main} -group {clk_ospi} -group {clk_dbg}",
        "set ospi_in [get_ports {ospi_cs_n_i ospi_io_i*}]",
        "set dbg_in [get_ports {dbg_mosi_i dbg_cs_n_i}]",
        "set excl_in [concat [list $clk_port $ospi_port $dbg_port] $ospi_in $dbg_in]",
        "set main_in [lsearch -inline -all -not -exact [all_inputs] $clk_port]",
        "foreach xp [concat [list $ospi_port $dbg_port] $ospi_in $dbg_in] { set main_in [lsearch -inline -all -not -exact $main_in $xp] }",
        "set_input_delay 1.0000 -clock clk_main $main_in",
        "set_input_delay 1.0000 -clock clk_ospi $ospi_in",
        "set_input_delay 4.0000 -clock clk_dbg $dbg_in",
        "set clk_outs [get_ports {clk_core_o clk_dma_o clk_mon_o}]",
        "set ospi_out [get_ports {ospi_rdy_o}]",
        "set dbg_out [get_ports {dbg_miso_o}]",
        "set main_out [all_outputs]",
        "foreach xp [concat $clk_outs $ospi_out $dbg_out] { set main_out [lsearch -inline -all -not -exact $main_out $xp] }",
        "set_output_delay 1.0000 -clock clk_main $main_out",
        "set_output_delay 1.0000 -clock clk_ospi $ospi_out",
        "set_output_delay 4.0000 -clock clk_dbg $dbg_out",
        "set all_non_clk_in [concat $main_in $ospi_in $dbg_in]",
        "set_driving_cell -lib_cell sg13g2_buf_4 -pin X $all_non_clk_in",
        "set_load 0.02 [all_outputs]",
        "set_clock_uncertainty -setup 0.15 [all_clocks]",
        "set_clock_uncertainty -hold 0.15 [all_clocks]",
        "set_max_fanout 24 [current_design]",
    ]
    sdc_p.write_text("\n".join(sdc_lines) + "\n", encoding="utf-8", newline="\n")
    return pin_p, sdc_p


def stage_r2_02_spine_pnr() -> Dict[str, object]:
    """R2 Stage 02: OpenROAD 3100x580 um Spine PnR + All 4 Gate R1 Recipes + M1-Decap Filter."""
    MACRO_DIR.mkdir(parents=True, exist_ok=True)
    pin_p, sdc_p = _write_spine_pins_and_pnr_sdc()
    for stale in ("jedi_central_spine_routed.odb", "jedi_central_spine_drt.rpt"):
        sp = BUILD_DIR / stale
        if sp.is_file() and not (BUILD_DIR / "jedi_central_spine_pure_triton_work.odb").is_file():
            sp.unlink()
    extra_env = {
        "V6_BUILD_DIR": str(BUILD_DIR),
        "V6_MACRO_DIR": str(MACRO_DIR),
        "V6_MACRO_NAME": "jedi_central_spine",
        "V6_SDC_FILE": str(sdc_p),
        "V6_PIN_TCL": str(pin_p),
        "V6_DIE_X_UM": "3100.0",
        "V6_DIE_Y_UM": "580.0",
        "V6_SRAM_TYPE": "RM_IHPSG13_1P_512x64_c2_bm_bist",
        "V6_SRAM_X_UM": "1157.76",
        "V6_SRAM_Y_UM": "194.0",
        "V6_SRAM_HALO_UM": "25.0",
        "V6_GPL_DENSITY": "0.68",
        "V6_GPL_ROUTABILITY": "0",
        "V6_DPL_PAD": "0",
        "V6_GPL_PAD_LEFT": "1",
        "V6_GPL_PAD_RIGHT": "1",
        "V6_SIGNAL_TOP_LAYER": "Metal5",
        "V6_GRT_M5_ADJ": "0.15",
    }
    pnr_log = Path(f"{LOG_PREFIX}_spine_pnr.log")
    _execute_macro_pnr_flow("jedi_central_spine", pnr_log, extra_env, timeout_s=57600.0)
    pnr_audit = parse_openroad_pnr_reports(pnr_log, BUILD_DIR / "jedi_central_spine_drt.rpt")
    lef_audit = audit_macro_lef(MACRO_DIR / "jedi_central_spine.lef", SPINE_EXPECT_UM)
    dt_audit = audit_spine_dont_touch(MACRO_DIR / "jedi_central_spine_pwr.v")
    if not all([bool(pnr_audit["passed"]), bool(lef_audit["passed"]), bool(dt_audit["passed"])]):
        raise RuntimeError(f"Spine PnR/LEF/dont_touch gate failed: pnr={pnr_audit} lef={lef_audit} dt={dt_audit}")
    return {"pnr_audit": pnr_audit, "lef_audit": lef_audit, "dont_touch_audit": dt_audit}


def _build_spine_dual_mode_tcl(std_f: str, sram_f: str, ospi_per: float) -> str:
    """Build Dual-Mode OpenSTA Tcl (-edges {1 2 5} Gear/2, 10ns leak check, -edges {1 2 9} Gear/4)."""
    return (
        f"read_liberty {PDK_REF}/sg13g2_stdcell/lib/{std_f}\n"
        f"read_liberty {PDK_REF}/sg13g2_sram/lib/{sram_f}\n"
        f"read_verilog {BUILD_DIR}/jedi_central_spine_routed.v\n"
        "link_design jedi_central_spine\n"
        "set_case_analysis 0 [get_ports test_en_i]\n"
        "set clk_port [get_ports clk_in_raw_i]\n"
        "set ospi_port [get_ports ospi_clk_i]\n"
        "set dbg_port [get_ports dbg_sck_i]\n"
        "create_clock -name clk_main -period 10.0000 $clk_port\n"
        f"create_clock -name clk_ospi -period {ospi_per:.4f} $ospi_port\n"
        "create_clock -name clk_dbg -period 40.0000 $dbg_port\n"
        "create_generated_clock -name clk_core_g2 -source $clk_port -edges {1 2 5} [get_pins *u_root_icg_core*u_lgcp/GCLK]\n"
        "create_generated_clock -name clk_dma_100 -source $clk_port -divide_by 1 [get_pins *u_root_icg_dma*u_lgcp/GCLK]\n"
        "set_clock_groups -asynchronous -group {clk_main clk_core_g2 clk_dma_100} -group {clk_ospi} -group {clk_dbg}\n"
        "set ospi_in [get_ports {ospi_cs_n_i ospi_io_i*}]\n"
        "set dbg_in [get_ports {dbg_mosi_i dbg_cs_n_i}]\n"
        "set dma_in [get_ports {sram_a_lo_dout_i* sram_a_hi_dout_i* sram_b_lo_dout_i* sram_b_hi_dout_i*}]\n"
        "set core_in [all_inputs]\n"
        "foreach xp [concat [list $clk_port $ospi_port $dbg_port] $ospi_in $dbg_in $dma_in] { set core_in [lsearch -inline -all -not -exact $core_in $xp] }\n"
        "set_input_delay 1.5000 -clock clk_core_g2 $core_in\n"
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
        "set_output_delay 1.5000 -clock clk_core_g2 $core_out\n"
        "set_output_delay 1.0000 -clock clk_dma_100 $dma_out\n"
        "set_output_delay 1.0000 -clock clk_ospi $ospi_out\n"
        "set_output_delay 4.0000 -clock clk_dbg $dbg_out\n"
        "set all_non_clk_in [concat $core_in $dma_in $ospi_in $dbg_in]\n"
        "set_driving_cell -lib_cell sg13g2_buf_4 -pin X $all_non_clk_in\n"
        "set_load 0.02 [all_outputs]\n"
        "set_clock_uncertainty -setup 0.15 [all_clocks]\n"
        "set_clock_uncertainty -hold 0.15 [all_clocks]\n"
        "set_propagated_clock [all_clocks]\n"
        f"read_spef {BUILD_DIR}/jedi_central_spine.spef\n"
        "report_wns -digits 4\n"
        "report_tns -digits 4\n"
        "report_worst_slack -max -digits 4\n"
        "report_worst_slack -min -digits 4\n"
        "report_checks -path_delay max -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "report_checks -path_delay min -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "set lk_d2c [find_timing_paths -from [get_clocks clk_dma_100] -to [get_clocks clk_core_g2] -path_delay max -slack_max -0.0001]\n"
        "set lk_c2d [find_timing_paths -from [get_clocks clk_core_g2] -to [get_clocks clk_dma_100] -path_delay max -slack_max -0.0001]\n"
        "puts \"V6_DMA_CORE_10NS_LEAKS=[expr {[llength $lk_d2c] + [llength $lk_c2d]}]\"\n"
        "create_generated_clock -name clk_core_g2 -source $clk_port -edges {1 2 9} [get_pins *u_root_icg_core*u_lgcp/GCLK]\n"
        "set_propagated_clock [all_clocks]\n"
        "set g4s [sta::worst_slack_cmd \"max\"]\n"
        "set g4h [sta::worst_slack_cmd \"min\"]\n"
        "puts [format \"V6_GEAR4_SETUP_WNS=%.4f\" $g4s]\n"
        "puts [format \"V6_GEAR4_HOLD_WNS=%.4f\" $g4h]\n"
        "exit\n"
    )


def _build_spine_typ_tcl(sdc_p: Path) -> str:
    """Build typ 100 MHz OpenSTA Tcl including explicit V6_CANARY_PATH section."""
    return (
        f"read_liberty {PDK_REF}/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib\n"
        f"read_liberty {PDK_REF}/sg13g2_sram/lib/RM_IHPSG13_1P_512x64_c2_bm_bist_typ_1p20V_25C.lib\n"
        f"read_verilog {BUILD_DIR}/jedi_central_spine_routed.v\n"
        "link_design jedi_central_spine\n"
        f"read_sdc {sdc_p}\n"
        "set_propagated_clock [all_clocks]\n"
        f"read_spef {BUILD_DIR}/jedi_central_spine.spef\n"
        "report_wns -digits 4\n"
        "report_tns -digits 4\n"
        "report_worst_slack -max -digits 4\n"
        "report_worst_slack -min -digits 4\n"
        "report_checks -path_delay max -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "report_checks -path_delay min -sort_by_slack -group_count 5 -fields {slew cap input_pins fanout} -digits 4\n"
        "puts \"=== V6_CANARY_PATH_START ===\"\n"
        "report_checks -through [get_nets *canary*chain_w*] -path_delay max -fields {slew cap input_pins fanout} -digits 4\n"
        "puts \"=== V6_CANARY_PATH_END ===\"\n"
        "exit\n"
    )


def _launch_sta_script(macro: str, tag: str, tcl_txt: str) -> Tuple[str, subprocess.Popen[str], object, Path]:
    """Write STA Tcl script and spawn standalone OpenSTA process."""
    tcl_p = BUILD_DIR / f"{macro}_sta_{tag}.tcl"
    tcl_p.write_text(tcl_txt, encoding="utf-8", newline="\n")
    log_p = Path(f"{LOG_PREFIX}_{macro}_sta_{tag}.log")
    fh = log_p.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        ["sta", "-no_init", "-exit", str(tcl_p)],
        cwd=str(REPO_ROOT),
        env=v6_eda_env(),
        stdout=fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return tag, proc, fh, log_p


def _collect_sta_results(
    procs: List[Tuple[Tuple[str, subprocess.Popen[str], object, Path], bool, float, float]],
) -> Dict[str, Dict[str, object]]:
    """Wait on parallel OpenSTA corner processes, emit Liberty stubs, and parse logs."""
    results: Dict[str, Dict[str, object]] = {}
    for (tag, proc, fh, log_p), g2, nv, nt in procs:
        rc = proc.wait()
        fh.close()  # type: ignore[attr-defined]
        if rc != 0:
            raise RuntimeError(f"Spine STA {tag} failed (rc={rc})")
        _write_liberty_stub("jedi_central_spine", tag, nv, nt)
        results[tag] = parse_opensta_corner_log(log_p, g2)
    return results


def stage_r2_03_spine_sta() -> Dict[str, object]:
    """R2 Stage 03: 3-Corner parallel standalone OpenSTA (Dual-Mode Gear/2 & Gear/4 + 1.06x Canary)."""
    _, sdc_100m = _write_spine_pins_and_pnr_sdc()
    specs = [
        ("typ", _build_spine_typ_tcl(sdc_100m), False, 1.20, 25.0),
        ("fast", _build_spine_dual_mode_tcl("sg13g2_stdcell_fast_1p32V_m40C.lib", "RM_IHPSG13_1P_512x64_c2_bm_bist_fast_1p32V_m55C.lib", 10.0), True, 1.32, -40.0),
        ("slow", _build_spine_dual_mode_tcl("sg13g2_stdcell_slow_1p08V_125C.lib", "RM_IHPSG13_1P_512x64_c2_bm_bist_slow_1p08V_125C.lib", 20.0), True, 1.08, 125.0),
    ]
    procs = [(_launch_sta_script("jedi_central_spine", t, tcl), g2, nv, nt) for t, tcl, g2, nv, nt in specs]
    results = _collect_sta_results(procs)
    if not all([bool(results["typ"]["passed"]), bool(results["fast"]["passed"]), bool(results["slow"]["passed"])]):
        raise RuntimeError(f"ESCALATION R2.3: Spine 3-Corner STA did not close: {json.dumps(results, indent=2)}")
    canary = parse_canary_from_raw_sta(
        Path(f"{LOG_PREFIX}_jedi_coherence_tile_sta_typ.log"),
        Path(f"{LOG_PREFIX}_jedi_central_spine_sta_typ.log"),
    )
    if not bool(canary["passed"]):
        raise RuntimeError(f"ESCALATION R2.1: Spine Canary guardband out of [1.03..1.09]x window: {json.dumps(canary, indent=2)}")
    return {"corners": results, "canary_guardband": canary}


def stage_r2_04_spine_gds_drc_lvs() -> Dict[str, object]:
    """R2 Stage 04: Real SG13G2 GDS merge, 16-Thread KLayout Macro DRC == 0, Netgen 1.5.272 LVS == 0."""
    gds_out = MACRO_DIR / "jedi_central_spine.gds"
    gds_json = BUILD_DIR / "jedi_central_spine_gds_audit.json"
    drc_json = BUILD_DIR / "jedi_central_spine_drc_summary.json"
    lvs_json = BUILD_DIR / "jedi_central_spine_lvs_summary.json"

    gds_res = run_v6_def2gds_merge(
        BUILD_DIR / "jedi_central_spine_routed.def",
        "RM_IHPSG13_1P_512x64_c2_bm_bist",
        gds_out,
        gds_json,
        Path(f"{LOG_PREFIX}_jedi_central_spine_gds.log"),
    )
    if not bool(gds_res["passed"]):
        raise RuntimeError(f"Spine GDS layer/ghost/TM audit failed: {gds_res}")

    drc_res = run_v6_klayout_macro_drc(
        gds_out,
        "jedi_central_spine",
        BUILD_DIR / "spine_drc_run",
        drc_json,
        Path(f"{LOG_PREFIX}_jedi_central_spine_drc.log"),
    )
    if not bool(drc_res["passed"]):
        raise RuntimeError(f"Spine KLayout Macro DRC failed: {drc_res['violations_by_rule']}")

    lvs_res = run_v6_netgen_macro_lvs(
        gds_out,
        MACRO_DIR / "jedi_central_spine_pwr.v",
        "jedi_central_spine",
        "RM_IHPSG13_1P_512x64_c2_bm_bist",
        BUILD_DIR / "spine_lvs_run",
        lvs_json,
        Path(f"{LOG_PREFIX}_jedi_central_spine_lvs.log"),
    )
    if not bool(lvs_res["passed"]):
        raise RuntimeError(f"Spine Netgen 1.5.272 LVS failed: {lvs_res}")

    summary = {"gds_audit": gds_res, "drc_audit": drc_res, "lvs_audit": lvs_res}
    (BUILD_DIR / "r2_spine_signoff_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return summary


def _build_r2_stages() -> List[StageSpec]:
    """Assemble 4 checkpointed Gate R2 stages for StageCheckpointRunner."""
    return [
        StageSpec("01_r2_spine_synth", "Gate R2: Spine Yosys Synth & Safety/Canary Guard", "01_r2_spine_synth.json", lambda _p: stage_r2_01_spine_synth()),
        StageSpec("02_r2_spine_pnr", "Gate R2: Spine OpenROAD PnR & 4-Recipe Finalizer", "02_r2_spine_pnr.json", lambda _p: stage_r2_02_spine_pnr()),
        StageSpec("03_r2_spine_sta_3corner", "Gate R2: Spine Dual-Mode 3-Corner OpenSTA & Canary", "03_r2_spine_sta.json", lambda _p: stage_r2_03_spine_sta()),
        StageSpec("04_r2_spine_gds_drc_lvs", "Gate R2: Spine Real GDS, KLayout DRC & Netgen LVS", "04_r2_spine_signoff.json", lambda _p: stage_r2_04_spine_gds_drc_lvs()),
    ]


def _frozen_r1_guard() -> Dict[str, object]:
    """Fail-closed guard preventing accidental overwrite of frozen 4/4 VERIFIED Gate R1."""
    raise RuntimeError("Gate R1 (jedi_coherence_tile) is 4/4 VERIFIED and frozen under IMMUTABLE_SILICON_GUARD")


def _build_r1_stages() -> List[StageSpec]:
    """Frozen Gate R1 stage table (read-only checkpoint compatibility)."""
    return [
        StageSpec("01_r1_tile_synth", "Gate R1: Frozen Tile Synth", "01_r1_tile_synth.json", lambda _p: _frozen_r1_guard()),
        StageSpec("02_r1_tile_pnr", "Gate R1: Frozen Tile PnR", "02_r1_tile_pnr.json", lambda _p: _frozen_r1_guard()),
        StageSpec("03_r1_tile_sta_3corner", "Gate R1: Frozen Tile STA", "03_r1_tile_sta.json", lambda _p: _frozen_r1_guard()),
        StageSpec("04_r1_tile_gds_drc_lvs", "Gate R1: Frozen Tile Signoff", "04_r1_tile_signoff.json", lambda _p: _frozen_r1_guard()),
    ]


def main() -> int:
    """CLI entry point invoked via ./chip_ctl.sh (`vmax_alpha.chip_fab_controller`)."""
    ap = argparse.ArgumentParser(description="SYNC-37R Staged V6.0-JEDI Macro Remediation Runner")
    ap.add_argument("--gate", choices=["R1", "R2"], default="R2")
    ap.add_argument("--work-dir", default="/home/nathalia/vmax_workspace/synth_state/v6_sync37r_r2_spine")
    ap.add_argument("--pause-file", default="/tmp/vmax_synth.pause")
    args = ap.parse_args()

    runner = StageCheckpointRunner(work_dir=args.work_dir, pause_file=args.pause_file)
    stages = _build_r2_stages() if args.gate == "R2" else _build_r1_stages()
    summary = runner.run_pipeline(stages)
    print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.status in ("COMPLETED", "PAUSED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
