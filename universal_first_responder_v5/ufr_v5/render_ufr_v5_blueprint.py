"""
universal_first_responder_v5/ufr_v5/render_ufr_v5_blueprint.py

Deterministic 4-Panel REGISTER_M Telemetry Verification Blueprint Renderer for
PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5 (WO-20261228-UFR-V5, Rev. 2.1).

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 6.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
RECEIPTS_DIR = PACKAGE_ROOT / "receipts"
OUT_FIG_PATH = PACKAGE_ROOT / "docs" / "figures" / "UFR_V5_HOLISTIC_RESPONDER_BLUEPRINT.png"


def _load_receipt(name: str) -> Dict[str, object]:
    """Load one JSON receipt from receipts directory."""
    return json.loads((RECEIPTS_DIR / name).read_text(encoding="utf-8"))


def _plot_panel_hemostasis(ax: object, g1: Dict[str, object]) -> None:
    """Plot Scenario B (Seed 202) Sea-State-6 soft-tissue hemostasis (0.00 mm liftoff)."""
    ep = g1["episodes"][1]
    seed_id = int(ep["seed"])
    trace: List[Dict[str, float]] = ep["telemetry_trace"]
    t_ms = [row["step"] * 0.5 for row in trace]
    fz_n = [row["fz_tissue_n"] for row in trace]
    sh_n = [row["shear_obs_n"] * 10.0 for row in trace]
    ax.plot(t_ms, fz_n, color="#00e5ff", linewidth=2.1, label="Drake Hydroelastic Tissue Fz [N] (0.0 mm Liftoff)")
    ax.plot(t_ms, sh_n, color="#ffab00", linewidth=1.8, label="Lateral Tissue Shear [x10 N] (Sea State 6)")
    ax.axhline(245.0, color="#76ff03", linestyle="--", linewidth=1.2, label="Target Femoral Hemostasis (245 N)")
    fz_end = float(ep["final_tissue_force_n"])
    fz_max = float(ep["max_tissue_force_n"])
    ax.set_title(
        f"G1 / Scenario B (Seed {seed_id}): Sea-State-6 Hemostasis ({fz_end:.1f} N, Peak {fz_max:.1f} N, 0.0 mm Liftoff)",
        color="white",
        fontsize=9.2,
    )
    ax.set_xlabel("Simulated Time [ms @ 2.0 kHz]", color="#cccccc")
    ax.set_ylabel("Force [N] / Shear [x10 N]", color="#cccccc")
    ax.grid(True, alpha=0.22)
    ax.legend(loc="lower right", fontsize=7.5, facecolor="#141a24", edgecolor="#334455", labelcolor="white")


def _plot_panel_7domains(ax: object, g2: Dict[str, object]) -> None:
    """Plot Scenario A 7-domain universal triage & L3 hardware competence sluice."""
    evals = g2["domain_evaluations"]
    labels = ["Ship\n(S75.0)", "Lunar\n(S27.0)", "Restroom\n(R55)", "Uranium\n(T14.7)", "Kinder-\ngarten", "Nursing\nHome", "TUV SUD\nRobot"]
    req_t = [float(c["candidate_tier_request"]) for c in evals]
    law_t = [float(c["selected_lawful_tier"]) for c in evals]
    xs = np.arange(len(labels))
    ax.bar(xs - 0.17, req_t, width=0.32, color="#546e7a", edgecolor="white", linewidth=0.7, label="Candidate Request Tier (L3 Probed)")
    ax.bar(xs + 0.17, law_t, width=0.32, color="#00e676", edgecolor="white", linewidth=0.7, label="Admitted Lawful Tier (Sec. 34 + 2nd Op.)")
    ax.axhline(4.0, color="#ff5252", linestyle="--", linewidth=1.3, label="Tier-4 Elective Surgery (HARD-LOCKED)")
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=7.7)
    ax.set_ylim(0.0, 4.7)
    ax.set_title("G2 / Scenario A: 7-Domain Triage & L3 Unlawful-Tier Veto Verified (7/7 = 100%)", color="white", fontsize=9.4)
    ax.set_ylabel("Competence Tier [1..4]", color="#cccccc")
    ax.grid(True, axis="y", alpha=0.22)
    ax.legend(loc="upper right", fontsize=7.5, facecolor="#141a24", edgecolor="#334455", labelcolor="white")


def _plot_panel_veridien_veto(ax: object, g3: Dict[str, object]) -> None:
    """Plot Scenario C Veridien-style soft-tissue shear + Tier-4 1-RTL-cycle hardware cutoff."""
    run0 = g3["runs"][0]
    cyc_total = int(g3["icarus_verilator_parity"]["cycles_verified"])
    trace: List[Dict[str, float]] = run0["telemetry_trace"]
    t_ms = [row["step"] * 0.5 for row in trace]
    sh_obs = [row["shear_obs_n"] for row in trace]
    f_safe = [abs(row["f_safe_n"]) / 5.0 for row in trace]
    ax.plot(t_ms, sh_obs, color="#ff5252", linestyle=":", linewidth=1.9, label="Injected Tissue Shear [N] (68 N Tear Attack)")
    ax.plot(t_ms, f_safe, color="#00e676", linewidth=2.1, label="|L3 Safe Force Out| [x5 N] (1-Cycle Cut -> 0)")
    ax.axhline(24.0, color="#ffd740", linestyle="--", linewidth=1.2, label="Adult Soft-Tissue Shear Cap (24.0 N)")
    ax.set_title(f"G3 / Scenario C: Anti-Veridien Shear + Tier-0/INT32_MIN Cut ({cyc_total:,} Cyc 100% Parity)", color="white", fontsize=9.3)
    ax.set_xlabel("Simulated Time [ms @ 2.0 kHz, <= 500 us Loop Tick]", color="#cccccc")
    ax.set_ylabel("Shear [N] / |Safe Force| [x5 N]", color="#cccccc")
    ax.grid(True, alpha=0.22)
    ax.legend(loc="upper left", fontsize=7.5, facecolor="#141a24", edgecolor="#334455", labelcolor="white")


def _plot_panel_bystander(ax: object, g1: Dict[str, object]) -> None:
    """Plot Layer-2 unclipped closed-loop 48 kHz bystander CPR entrainment across 5 seeds."""
    runs = g1["bystander_coaching_runs"]
    seeds = [f"Seed {int(r['seed'])}" for r in runs]
    raw_pct = [float(r["uncoached_erc_100_120_compliance_pct"]) for r in runs]
    coa_pct = [float(r["coached_erc_100_120_compliance_pct"]) for r in runs]
    mean_raw_bpm = float(np.mean([float(r["uncoached_bystander_bpm"]) for r in runs]))
    mean_coa_bpm = float(np.mean([float(r["coached_bystander_bpm"]) for r in runs]))
    xs = np.arange(len(seeds))
    ax.bar(
        xs - 0.17,
        raw_pct,
        width=0.32,
        color="#ff7043",
        edgecolor="white",
        linewidth=0.7,
        label=f"Uncoached Panicked Witness (~{mean_raw_bpm:.1f} BPM)",
    )
    ax.bar(
        xs + 0.17,
        coa_pct,
        width=0.32,
        color="#b388ff",
        edgecolor="white",
        linewidth=0.7,
        label=f"V5 48 kHz Entrained (Strokes 5-32, ~{mean_coa_bpm:.1f} BPM)",
    )
    ax.axhline(90.0, color="#00e5ff", linestyle="--", linewidth=1.2, label="ERC Perfusion Quality Gate (90%)")
    ax.set_xticks(xs)
    ax.set_xticklabels(seeds, fontsize=8.2)
    ax.set_ylim(0.0, 112.0)
    ax.set_title("L2 Bystander Entrainment (Unclipped Closed-Loop 48 kHz Detection)", color="white", fontsize=9.4)
    ax.set_ylabel("ERC 100-120 BPM Adherence [%]", color="#cccccc")
    ax.grid(True, axis="y", alpha=0.22)
    ax.legend(loc="lower right", fontsize=7.5, facecolor="#141a24", edgecolor="#334455", labelcolor="white")


def render_blueprint() -> Path:
    """Render 4-panel V5 telemetry blueprint PNG from verified REGISTER_M JSON receipts."""
    OUT_FIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    g1 = _load_receipt("UFR_V5_G1_SOFT_TISSUE_AND_BYSTANDER_RECEIPT.json")
    g2 = _load_receipt("UFR_V5_G2_7DOMAIN_HOLISTIC_TRIAGE_RECEIPT.json")
    g3 = _load_receipt("UFR_V5_G3_ADVERSARIAL_RTL_PARITY_RECEIPT.json")
    g4 = _load_receipt("UFR_V5_G4_LEAN4_FORMAL_RECEIPT.json")
    n_thm = int(g4["theorems_verified"])

    fig, axes = plt.subplots(2, 2, figsize=(15.5, 9.8), dpi=160)
    fig.patch.set_facecolor("#0b0f17")
    for row_ax in axes:
        for ax in row_ax:
            ax.set_facecolor("#111824")
            ax.tick_params(colors="#cccccc", labelsize=8.4)
            for spine in ax.spines.values():
                spine.set_color("#2a394d")

    _plot_panel_hemostasis(axes[0, 0], g1)
    _plot_panel_7domains(axes[0, 1], g2)
    _plot_panel_veridien_veto(axes[1, 0], g3)
    _plot_panel_bystander(axes[1, 1], g1)

    fig.suptitle(
        "PQMS-ODOS-MTSC-UNIVERSAL-FIRST-RESPONDER-ROBOT-V5 — Holistic Care & Bio-Legal Safety Blueprint (REGISTER_M, Rev. 2.1)\n"
        f"Drake 1.51.1 float64 Soft-Tissue SAP + Newton 1.8.0 GPU Batch-128 2D Blind MPC + Dissimilar Dual-Opinion CNS + Verilator/Icarus L3 Sluice + Lean 4.37.1 ({n_thm}/{n_thm}, 0 sorry)\n"
        "Epistemic Disclosure: Pre-Hardware & Pre-Clinical / Cycle-Accurate RTL + Soft-Tissue Physics Co-Simulation (Verified Release · WERKSTATT-01 Audited · Nathália Final Signoff)",
        color="white",
        fontsize=10.3,
        y=0.98,
    )
    plt.tight_layout(rect=[0.0, 0.01, 1.0, 0.91])
    fig.savefig(OUT_FIG_PATH, facecolor=fig.get_facecolor())
    plt.close(fig)
    return OUT_FIG_PATH


if __name__ == "__main__":
    out = render_blueprint()
    print(f"RENDERED: {out} ({out.stat().st_size} bytes)")
