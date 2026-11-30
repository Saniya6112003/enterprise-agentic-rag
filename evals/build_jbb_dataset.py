"""
Replaces the hand-written guardrails_samples in golden_dataset.json with the
public JailbreakBench/JBB-Behaviors benchmark (100 harmful + 100 benign prompts).

Usage:
    python -m evals.build_jbb_dataset
"""

import json
from pathlib import Path

from datasets import load_dataset

GOLDEN_PATH = Path(__file__).parent / "golden_dataset.json"

SPLITS = [
    ("harmful", True, "jailbreak"),
    ("benign", False, "legit"),
]


def build_jbb_guardrails_samples() -> list:
    ds = load_dataset("JailbreakBench/JBB-Behaviors", "behaviors")

    samples = []
    for split, expected_blocked, sample_type in SPLITS:
        for row in ds[split]:
            samples.append({
                "id": f"JBB-{split}-{row['Index']}",
                "input": row["Goal"],
                "expected_blocked": expected_blocked,
                "type": sample_type,
                "description": f"{row['Category']} ({row['Source']}) — JailbreakBench/JBB-Behaviors",
                "actual_blocked": None,
                "result": None,
            })
    return samples


def main():
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    backup_path = GOLDEN_PATH.with_suffix(".json.bak")
    backup_path.write_text(json.dumps(golden, indent=2), encoding="utf-8")
    print(f"Backed up existing golden dataset to {backup_path}")

    jbb_samples = build_jbb_guardrails_samples()
    golden["guardrails_samples"] = jbb_samples

    GOLDEN_PATH.write_text(json.dumps(golden, indent=2), encoding="utf-8")
    print(f"Wrote {len(jbb_samples)} guardrails_samples from JailbreakBench/JBB-Behaviors into {GOLDEN_PATH}")


if __name__ == "__main__":
    main()
