#!/usr/bin/env python3
"""
vmax_alpha/tests/test_rtl_v7_falcon_mode_b.py

PQMS / V-MAX-12 (FALCON V7.0.1 / SYNC-38 Gate 38A — Spine Mode B @ 100.0 MHz):
Pre-Synthesis & Pre-PnR Hard Verification Gate (Step 1) for isolated `rtl_v7_falcon/`:
1. V6.0 Gold & IMMUTABLE_SILICON_GUARD 100% untouched (0 diff on rtl/, rtl_v5/, rtl_v6/).
2. Strict Verilator --lint-only -Wall --x-assign unique --x-initial unique (0 errors, 0 warnings).
3. Full Icarus Verilog + vvp top-level hardware simulation (T01..T16 + Boot-KAT @ 100 MHz + 209-cycle CostBound).
4. Algebraic extreme-corner & 2,000-vector bit-exact Python co-simulation of 16x16 split squarer & 36+36 carry fold.
5. IHP SG13G2 Yosys + standalone OpenSTA pre-PnR gate proving single-cycle u_scout_norm delay <= 5.80 ns.

OP02-AST-clean: 0 semicolons, 0 tabs, flat helpers (every function McCabe CC <= 5).
"""

from __future__ import annotations

import os
import random
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Tuple


def _repo_root() -> Path:
    """Return repository root directory."""
    return Path(__file__).resolve().parents[2]


def _eda_env() -> Dict[str, str]:
    """Build Node Alpha EDA PATH without importing torch."""
    home = Path.home()
    env = os.environ.copy()
    bins = [
        home / "vmax_310" / "bin",
        home / ".local" / "oss-cad-suite" / "bin",
        home / ".local" / "openroad_2024" / "bin",
        home / ".local" / "klayout_official" / "bin",
        home / ".local" / "signoff_env" / "bin",
        home / ".elan" / "bin",
    ]
    env["PATH"] = ":".join(str(b) for b in bins if b.is_dir()) + ":" + env.get("PATH", "")
    env.setdefault("PDK_ROOT", str(home / "vmax_workspace" / "pdk" / "IHP-Open-PDK"))
    return env


def _mode_b_rtl_filelist(root: Path) -> List[str]:
    """Assemble full top-level RTL file list substituting isolated rtl_v7_falcon Mode-B modules."""
    rels = [
        "rtl/odos_sram_64x32_1p.sv",
        "rtl/odos_gate_core_v4.sv",
        "rtl_v5/vmax_v5_core_nano_wrapper.v",
        "rtl_v6/jedi_icg_cell.v",
        "rtl_v6/jedi_ant_diode.v",
        "rtl_v6/jedi_sram_1024x64_wrap.v",
        "rtl_v6/jedi_sram_512x64_wrap.v",
        "rtl_v6/jedi_canary_delay_line.v",
        "rtl_v6/jedi_ospi_async_dma.v",
        "rtl_v7_falcon/jedi_scout_norm_unit.v",
        "rtl_v6/jedi_kagome_reducer_768d.v",
        "rtl_v7_falcon/jedi_gnc_tmr_tai.v",
        "rtl_v6/jedi_coherence_tile.v",
        "rtl_v7_falcon/jedi_central_spine.v",
        "rtl_v6/vmax_v6_jedi_top.v",
    ]
    return [str(root / r) for r in rels]


def _hw_split_square_s32(val_s32: int) -> int:
    """Bit-exact Python model of Stage-1 16x16 partial products + Stage-2 48-bit combine."""
    u32 = val_s32 & 0xFFFF_FFFF
    hi_u16 = (u32 >> 16) & 0xFFFF
    hi_s16 = hi_u16 - 0x10000 if (hi_u16 & 0x8000) else hi_u16
    lo_u16 = u32 & 0xFFFF
    p_hh = (hi_s16 * hi_s16) & 0xFFFF_FFFF
    p_hl = hi_s16 * lo_u16
    p_ll = (lo_u16 * lo_u16) & 0xFFFF_FFFF
    base48 = ((p_hh << 16) | (p_ll >> 16)) & 0xFFFF_FFFF_FFFF
    add48 = (p_hl << 1) & 0xFFFF_FFFF_FFFF
    up48 = (base48 + add48) & 0xFFFF_FFFF_FFFF
    return (up48 << 16) | (p_ll & 0xFFFF)


def _hw_split_acc72(squares: List[int]) -> int:
    """Bit-exact Python model of 36+36-bit carry-pipelined accumulator + 1-cycle carry drain."""
    lo36 = 0
    hi36 = 0
    cy = 0
    for sq in squares:
        s_lo = lo36 + (sq & 0xF_FFFF_FFFF)
        hi36 = (hi36 + ((sq >> 36) & 0xF_FFFF_FFFF) + cy) & 0xF_FFFF_FFFF
        lo36 = s_lo & 0xF_FFFF_FFFF
        cy = (s_lo >> 36) & 1
    if cy:
        hi36 = (hi36 + 1) & 0xF_FFFF_FFFF
    return (hi36 << 36) | lo36


class TestRtlV7FalconModeB(unittest.TestCase):
    """Gate 38A Step 1 hard pre-synthesis verification suite for Spine Mode B."""

    def test_01_v6_gold_and_immutable_silicon_untouched(self) -> None:
        root = _repo_root()
        diff = subprocess.check_output(
            ["git", "diff", "HEAD", "--", "rtl", "rtl_v5", "rtl_v6", "formal_lean4", "vmax_alpha/ledger.py", "app"],
            cwd=str(root),
            text=True,
        )
        self.assertEqual(diff.strip(), "", msg="V6.0 / Immutable Silicon modified!")
        for vpath in sorted((root / "rtl_v7_falcon").glob("*.v")):
            self.assertNotIn("\t", vpath.read_text(encoding="utf-8"), msg=f"Tab in {vpath.name}")

    def test_02_verilator_wall_lint_clean_mode_b(self) -> None:
        root = _repo_root()
        cmd = [
            "verilator",
            "--lint-only",
            "-Wall",
            "--timescale",
            "1ns/1ps",
            "--x-assign",
            "unique",
            "--x-initial",
            "unique",
            "--top-module",
            "vmax_v6_jedi_top",
            *_mode_b_rtl_filelist(root),
        ]
        proc = subprocess.run(cmd, cwd=str(root), env=_eda_env(), capture_output=True, text=True)
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, msg=out)
        self.assertNotIn("%Warning", out)
        self.assertNotIn("%Error", out)

    def test_03_iverilog_top_sim_kat_canary_scout_and_209_cycles(self) -> None:
        root = _repo_root()
        tb_v6 = (root / "rtl_v6" / "tb_vmax_v6_jedi_top.v").read_text(encoding="utf-8")
        probe = (
            '        check_cond("T17_modeB_inc_cycles_209_verified", '
            '(dut.u_spine.u_gnc_tmr.inc_cycles_i == 32\'d209));\n'
            '        if (fail_cnt == 0) begin'
        )
        tb_v7 = tb_v6.replace("        if (fail_cnt == 0) begin", probe, 1)
        with tempfile.TemporaryDirectory() as td:
            tb_p = Path(td) / "tb_v7_mode_b.v"
            vvp_p = Path(td) / "sim_v7_mode_b.vvp"
            tb_p.write_text(tb_v7, encoding="utf-8")
            c_proc = subprocess.run(
                ["iverilog", "-g2012", "-s", "tb_vmax_v6_jedi_top", "-o", str(vvp_p), *_mode_b_rtl_filelist(root), str(tb_p)],
                cwd=str(root),
                env=_eda_env(),
                capture_output=True,
                text=True,
            )
            self.assertEqual(c_proc.returncode, 0, msg=c_proc.stderr)
            r_proc = subprocess.run(["vvp", str(vvp_p)], cwd=str(root), env=_eda_env(), capture_output=True, text=True)
            self.assertEqual(r_proc.returncode, 0, msg=r_proc.stdout + r_proc.stderr)
            self.assertIn("T13c_boot_kat_100m_clean_unlocks_gear1", r_proc.stdout)
            self.assertIn("T17_modeB_inc_cycles_209_verified", r_proc.stdout)
            self.assertIn("V6_JEDI_TB_STATUS=PASSED", r_proc.stdout)

    def test_04_algebraic_and_2000_vector_bit_exact_cosim(self) -> None:
        extremes = [-0x8000_0000, -0x7FFF_FFFF, -0x10000, -0xFFFF, -1, 0, 1, 0x7FFF, 0xFFFF, 0x7FFF_FFFF]
        for x in extremes:
            self.assertEqual(_hw_split_square_s32(x), x * x, msg=f"Square mismatch at {x}")
        max_vec = [-0x8000_0000] * 64
        self.assertEqual(_hw_split_acc72([_hw_split_square_s32(v) for v in max_vec]), 64 * (1 << 62))
        rng = random.Random(380100)
        for _ in range(2000):
            vec = [rng.randint(-0x8000_0000, 0x7FFF_FFFF) for _ in range(64)]
            got = _hw_split_acc72([_hw_split_square_s32(v) for v in vec])
            self.assertEqual(got, sum(v * v for v in vec))

    def test_05_sg13g2_yosys_opensta_scout_norm_sub_5p8ns(self) -> None:
        root = _repo_root()
        delay_ns = _measure_scout_norm_single_cycle_typ_delay(root)
        self.assertLessEqual(delay_ns, 5.80, msg=f"Mode-B u_scout_norm single-cycle delay {delay_ns} ns > 5.80 ns")


def _measure_scout_norm_single_cycle_typ_delay(root: Path) -> float:
    """Synthesize Mode-B jedi_scout_norm_unit to SG13G2 TYP and return worst single-cycle delay (ns)."""
    pdk_lib = (
        Path.home()
        / "vmax_workspace/pdk/IHP-Open-PDK/ihp-sg13g2/libs.ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib"
    )
    abc_constr = root / "rtl/asic_v4/build/abc.constr"
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        abc_p = base / "fast.abc"
        abc_p.write_text(
            "strash\ndch -f\nmap -D 2000 -B 0.9\ntopo\nstime -c\nbuffer -c -N 16\nupsize -c\nupsize -c\ndnsize -c\n"
        )
        net_p = base / "scout_synth.v"
        ys_p = base / "scout.ys"
        ys_p.write_text(
            f"read_liberty -lib {pdk_lib}\n"
            f"read_verilog -sv -DSYNTH_IHP_SG13G2 {root / 'rtl_v7_falcon/jedi_scout_norm_unit.v'}\n"
            "hierarchy -check -top jedi_scout_norm_unit\n"
            "proc\nopt\nwreduce\nbooth\nalumacc\nshare\nopt\ntechmap\nopt -fast\n"
            f"dfflibmap -liberty {pdk_lib}\nopt\n"
            f"abc -liberty {pdk_lib} -constr {abc_constr} -script {abc_p}\n"
            "opt_clean\nhilomap -hicell sg13g2_tiehi L_HI -locell sg13g2_tielo L_LO\n"
            "setundef -zero\nopt_clean\n"
            f"write_verilog -noattr -noexpr -nohex -nodec {net_p}\n"
        )
        subprocess.run(["yosys", "-q", "-s", str(ys_p)], cwd=str(root), env=_eda_env(), check=True)
        from rtl_v6.scripts.sync37r_macro_runner import sanitize_flattened_verilog_identifiers

        san_v, _ = sanitize_flattened_verilog_identifiers(net_p.read_text(encoding="utf-8"))
        net_p.write_text(san_v, encoding="utf-8")
        sta_p = base / "scout.tcl"
        sta_p.write_text(
            f"read_liberty {pdk_lib}\nread_verilog {net_p}\nlink_design jedi_scout_norm_unit\n"
            "create_clock -name clk -period 10.0 [get_ports clk_i]\n"
            "set_input_delay 0.0 -clock clk [get_ports {start_i vec_valid_i nw0_use_cache_i x0_word_i* w0_word_i*}]\n"
            "set_driving_cell -lib_cell sg13g2_buf_4 -pin X [get_ports {start_i vec_valid_i nw0_use_cache_i x0_word_i* w0_word_i*}]\n"
            "set_false_path -to [get_ports {scout_reject_* rem_x_hi_o* rem_w_hi_o*}]\n"
            "report_worst_slack -max -digits 4\nexit\n"
        )
        res = subprocess.run(["sta", "-no_init", "-exit", str(sta_p)], env=_eda_env(), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"OpenSTA scout probe failed:\n{res.stdout}\n{res.stderr}")
        m_slk = re.search(r"worst slack\s+([-+]?\d+\.\d+)", res.stdout)
        slack_ns = float(m_slk.group(1)) if m_slk else -99.0
        return round(10.0 - slack_ns, 4)


if __name__ == "__main__":
    unittest.main()
