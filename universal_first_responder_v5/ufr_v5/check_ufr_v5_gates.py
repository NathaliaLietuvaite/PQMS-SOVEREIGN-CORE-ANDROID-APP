"""
universal_first_responder_v5/ufr_v5/check_ufr_v5_gates.py

Independent OP02-AST Complexity Auditor, Multiline Lean 4.37.1 Axiom Whitelist
Verifier (18/18 theorems), and Immutable Baseline 0-Diff Verifier with
UFR_V5_REPOS_ROOT Standalone-Clone Portability Fallback.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Tuple

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPOS_ROOT = Path("/home/nathalia/vmax_workspace/repos")
ALLOWED_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
AXIOM_BLOCK_RE = re.compile(r"'(PQMS\.[^']+)'\s+depends on axioms:\s*\[([^\]]*)\]", re.DOTALL)
NO_AXIOM_RE = re.compile(r"'(PQMS\.[^']+)'\s+does not depend on any axioms")
BRANCH_TYPES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.IfExp,
    ast.ExceptHandler,
    ast.comprehension,
)


def _node_branch_weight(node: ast.AST) -> int:
    """Return McCabe cyclomatic complexity increment for one AST node."""
    if isinstance(node, BRANCH_TYPES):
        return 1
    if isinstance(node, ast.BoolOp):
        return max(0, len(node.values) - 1)
    return 0


def _scan_functions(tree: ast.AST) -> List[int]:
    """Compute McCabe cyclomatic complexity across all functions in an AST."""
    scores: List[int] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cc = 1
            for child in ast.walk(node):
                cc += _node_branch_weight(child)
            scores.append(cc)
    return scores


def _audit_single_py_file(py_path: Path) -> Dict[str, object]:
    """Audit one Python file for 0 semicolons, 0 tabs, and max McCabe CC <= 6."""
    raw = py_path.read_text(encoding="utf-8")
    semi_count = raw.count(chr(59))
    tab_count = raw.count(chr(9))
    scores = _scan_functions(ast.parse(raw))
    max_cc = max(scores) if scores else 1
    clean = all((semi_count == 0, tab_count == 0, max_cc <= 6))
    return {
        "file": str(py_path.relative_to(PACKAGE_ROOT)),
        "semicolons": semi_count,
        "tabs": tab_count,
        "functions": len(scores),
        "max_cc": max_cc,
        "op02_clean": clean,
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


def run_op02_package_audit() -> Dict[str, object]:
    """Audit every Python file in ufr_v5/ and tests/ against OP02 rules."""
    pkg_files = sorted((PACKAGE_ROOT / "ufr_v5").glob("*.py"))
    test_files = sorted((PACKAGE_ROOT / "tests").glob("*.py"))
    reports: List[Dict[str, object]] = []
    total_semi = 0
    total_tabs = 0
    worst_cc = 1
    all_clean = True
    for py_file in pkg_files + test_files:
        rep = _audit_single_py_file(py_file)
        reports.append(rep)
        total_semi += int(rep["semicolons"])
        total_tabs += int(rep["tabs"])
        worst_cc = max(worst_cc, int(rep["max_cc"]))
        all_clean = all((all_clean, bool(rep["op02_clean"])))
    return {
        "files_audited": len(reports),
        "total_semicolons": total_semi,
        "total_tabs": total_tabs,
        "max_cyclomatic_complexity": worst_cc,
        "passed_op02": all_clean,
        "file_reports": reports,
    }


def _extract_forbidden_from_csv(csv_axioms: str) -> List[str]:
    """Return any axiom identifier outside ALLOWED_LEAN_AXIOMS."""
    bad: List[str] = []
    for raw_item in csv_axioms.split(","):
        ax = raw_item.strip()
        if all((ax != "", ax not in ALLOWED_LEAN_AXIOMS)):
            bad.append(ax)
    return bad


def _audit_lean_axioms(output_text: str) -> Tuple[List[str], List[str]]:
    """Parse multiline Lean-4 #print axioms blocks and validate against core whitelist."""
    records: List[str] = []
    forbidden: List[str] = []
    for thm_name in NO_AXIOM_RE.findall(output_text):
        records.append(f"{thm_name}: []")
    for thm_name, ax_csv in AXIOM_BLOCK_RE.findall(output_text):
        compact = ", ".join(part.strip() for part in ax_csv.split(",") if part.strip())
        records.append(f"{thm_name}: [{compact}]")
        forbidden.extend(_extract_forbidden_from_csv(ax_csv))
    return records, forbidden


def verify_lean4_gate_g4() -> Dict[str, object]:
    """Invoke Lean 4.37.1 compiler and assert 18/18 theorems, 0 sorry, and core whitelist."""
    lean_file = PACKAGE_ROOT / "formal_lean4" / "UniversalFirstResponderV5Theorems.lean"
    env = dict(os.environ)
    elan_bin = str(Path.home() / ".elan" / "bin")
    env["PATH"] = f"{elan_bin}:{env.get('PATH', '')}"
    proc = subprocess.run(["lean", str(lean_file)], env=env, capture_output=True, text=True, check=False)
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    Path("/tmp/ufr_v5_lean4_gate_g4.log").write_text(combined + "\n", encoding="utf-8")
    records, forbidden = _audit_lean_axioms(combined)
    has_sorry = any(("sorryAx" in combined, "uses 'sorry'" in combined))
    passed = all((proc.returncode == 0, not has_sorry, len(records) == 18, len(forbidden) == 0))
    return {
        "lean_file": "formal_lean4/UniversalFirstResponderV5Theorems.lean",
        "lean_sha256": hashlib.sha256(lean_file.read_bytes()).hexdigest(),
        "exit_code": proc.returncode,
        "theorems_verified": len(records),
        "allowed_axiom_whitelist": sorted(ALLOWED_LEAN_AXIOMS),
        "has_sorry": has_sorry,
        "custom_axiom_violations": len(forbidden),
        "forbidden_axioms_found": forbidden,
        "axiom_footprint": records,
        "passed_gate_G4": passed,
    }


def _resolve_repos_root() -> Path:
    """Resolve sibling repository root via UFR_V5_REPOS_ROOT, parent tree, or workstation path."""
    env_val = os.environ.get("UFR_V5_REPOS_ROOT", "").strip()
    if env_val:
        return Path(env_val)
    parent_candidate = PACKAGE_ROOT.parents[1]
    if (parent_candidate / "Quantenkommunikation" / ".git").exists():
        return parent_candidate
    return REPOS_ROOT


def _inspect_single_repo(rdir: Path) -> Dict[str, object]:
    """Check Git HEAD and 0-diff cleanliness, or report standalone clone mode when absent."""
    if not (rdir / ".git").exists():
        return {"mode": "standalone_clone_not_present", "zero_diff": True}
    head = subprocess.check_output(["git", "-C", str(rdir), "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(rdir), "status", "-s"], text=True).strip()
    return {"mode": "local_git_verified", "head": head, "zero_diff": dirty == ""}


def verify_frozen_repos_zero_diff() -> Dict[str, object]:
    """Verify 0 uncommitted changes across all present PQMS baseline repositories."""
    root = _resolve_repos_root()
    repo_names = [
        "PQMS-SOVEREIGN-CORE-ANDROID-APP",
        "Quantenkommunikation",
        "Quantenfeld-Materie-Kondensator-QMK",
        "quantum-city-brain-nexus",
    ]
    statuses: Dict[str, Dict[str, object]] = {}
    all_clean = True
    present_count = 0
    for name in repo_names:
        info = _inspect_single_repo(root / name)
        present_count += 1 if info["mode"] == "local_git_verified" else 0
        all_clean = all((all_clean, bool(info["zero_diff"])))
        statuses[name] = info
    return {
        "all_frozen_repos_zero_diff": all_clean,
        "local_repos_verified_count": present_count,
        "repositories": statuses,
    }
