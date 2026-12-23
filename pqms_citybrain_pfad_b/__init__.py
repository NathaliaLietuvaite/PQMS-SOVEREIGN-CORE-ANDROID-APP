"""
pqms_citybrain_pfad_b

Pfad B (`B1 -> B2 -> B3`) — `Chip EC2` (`QMK-EVOL-SOC-V2`) + `FALCON V7.0.2`
Dual-SoC Co-Processor Bridge, Multi-Domain Empirical Quantum City Brain
Defragmentation & Near-Total-Safety Suite, and `FALCON QFN-64` Pin Contract.

OP02-AST-clean: 0 tabs, 0 semicolons.
"""

from .citybrain_multidomain_benchmark import (
    evaluate_avionics_adsb_domain,
    evaluate_sidewalk_humanoid_domain,
    evaluate_street_ngsim_domain,
    run_multidomain_citybrain_benchmark,
    verify_dataset_provenance,
)
from .dual_soc_verilator_sil import (
    quantize_delta_e_ceil_q15,
    quantize_rcf_floor_q15,
    run_dual_soc_sil_verification,
)
from .falcon_qfn64_pin_contract import (
    FALCON_QFN64_PINOUT,
    INTER_CHIP_BRIDGE_NETS,
    audit_ec2_falcon_qfn64_pin_contract,
)

__all__ = [
    "FALCON_QFN64_PINOUT",
    "INTER_CHIP_BRIDGE_NETS",
    "audit_ec2_falcon_qfn64_pin_contract",
    "evaluate_avionics_adsb_domain",
    "evaluate_sidewalk_humanoid_domain",
    "evaluate_street_ngsim_domain",
    "quantize_delta_e_ceil_q15",
    "quantize_rcf_floor_q15",
    "run_dual_soc_sil_verification",
    "run_multidomain_citybrain_benchmark",
    "verify_dataset_provenance",
]
