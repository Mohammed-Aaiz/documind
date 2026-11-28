"""Measure the conversation model's real device footprint and latency.

Usage (from ``backend/``)::

    ./venv/Scripts/python.exe scripts/measure_conversation_vram.py \
        --model Qwen/Qwen2.5-1.5B-Instruct --marks 10

What it reports, and what it does not
-------------------------------------

* ``plan`` / ``device`` / ``dtype`` / ``quantization`` — the *actual* loading
  decision made by ``generation.causal.plan_loading()``, with its reason.
* ``torch.cuda.max_memory_allocated()`` after load and after generation — the
  PyTorch allocator peak.  This is **not** the whole card: CUDA context,
  cuBLAS workspaces and (for 4-bit) the bitsandbytes kernels also consume VRAM.
* ``nvidia-smi`` used-memory sampled before, after load and after generation —
  the driver's own view, which includes those non-allocator allocations.
* Wall-clock latency for the generation call.

With a CPU-only torch build the script reports ``device: cpu`` and **no VRAM
figure**; it never substitutes RSS for VRAM or a guess for a measurement.

``--stress`` exercises the documented maxima instead of the demo prompt: the
maximum evidence blocks, each at its maximum length, plus the maximum number of
history turns.  That is the sustained-context case, and the one the 3.0 GiB
ceiling (``generation.causal.VRAM_CEILING_MIB``) must hold for.  The script
exits ``2`` when the measured peak (driver-reported when ``nvidia-smi`` is
available, else the allocator peak) is above the ceiling, so a run cannot be
described as within budget when it is not.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

def budget_verdict(
    allocator_peak_mib: float | None,
    driver_peak_mib: int | None,
    ceiling_mib: float,
) -> dict:
    """Decide whether a measurement is inside the ceiling.

    The driver figure is preferred when it exists: the allocator peak omits the
    CUDA context and the bitsandbytes kernels, so it can only flatter the run.
    ``peakMib`` is ``None`` when nothing was measured (CPU), and ``false`` in
    that case would wrongly imply an over-budget GPU result.
    """
    peak = float(driver_peak_mib) if driver_peak_mib is not None else allocator_peak_mib
    return {
        "ceilingMib": ceiling_mib,
        "peakUsedMib": peak,
        "peakSource": (
            "nvidia-smi" if driver_peak_mib is not None else "torch.cuda.max_memory_allocated"
        ),
        "withinCeiling": None if peak is None else peak <= float(ceiling_mib),
    }


EVIDENCE = (
    "Calibration interval: the lidar array must be recalibrated every 6 months "
    "by a certified technician. The maximum permissible range error is 2 percent "
    "over the full operating temperature range of -20 C to 60 C. Warranty: the "
    "lidar array is covered for 24 months from delivery, excluding physical damage."
)


def smi_used_mib() -> int | None:
    """Driver-reported used VRAM, or ``None`` when nvidia-smi is unavailable."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    first = (result.stdout or "").strip().splitlines()
    if not first:
        return None
    try:
        return int(first[0].strip())
    except ValueError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        default="Qwen/Qwen2.5-1.5B-Instruct",
        help="Model id or local directory (must already be provisioned).",
    )
    parser.add_argument("--marks", type=int, default=10, choices=(5, 10, 15))
    parser.add_argument("--cpu-only", action="store_true", help="Force the float32 CPU path.")
    parser.add_argument(
        "--stress",
        action="store_true",
        help="Max evidence blocks + max history turns (the sustained-context case).",
    )
    args = parser.parse_args()

    if args.cpu_only:
        os.environ["DOCUMIND_CONVERSATION_4BIT"] = "0"
    os.environ["DOCUMIND_CONVERSATION_MODEL"] = args.model

    from generation.causal import (
        MAX_HISTORY_CHARS,
        MAX_HISTORY_TURNS,
        MAX_PROMPT_BLOCKS,
        MAX_PROMPT_BLOCK_CHARS,
        VRAM_CEILING_MIB,
        conversation_model_status,
        generate_conversation_answer,
        is_conversation_model_available,
        plan_loading,
    )
    from generation.types import AnswerFormat, EvidenceBlock

    report: dict = {"model": args.model, "marks": args.marks}
    report["plan"] = plan_loading().__dict__
    report["smi_used_mib_before"] = smi_used_mib()

    started = time.perf_counter()
    available = is_conversation_model_available()
    report["load_seconds"] = round(time.perf_counter() - started, 2)
    report["available"] = available
    report["status"] = conversation_model_status()
    report["smi_used_mib_after_load"] = smi_used_mib()

    if not available:
        print(json.dumps(report, indent=2))
        print("\nThe configured model could not be loaded; no latency or VRAM is reported.")
        return 1

    if args.stress:
        blocks_payload = [
            EvidenceBlock(
                index=index + 1,
                content=(EVIDENCE * 2)[:MAX_PROMPT_BLOCK_CHARS],
                document_name="maintenance.pdf",
                page=index + 1,
                section="Calibration",
            )
            for index in range(MAX_PROMPT_BLOCKS)
        ]
        history_payload = [
            {
                "role": "user" if turn % 2 == 0 else "assistant",
                "content": (f"Turn {turn}: " + EVIDENCE)[:MAX_HISTORY_CHARS],
            }
            for turn in range(MAX_HISTORY_TURNS * 2)
        ]
    else:
        blocks_payload = [
            EvidenceBlock(
                index=1,
                content=EVIDENCE,
                document_name="maintenance.pdf",
                page=4,
                section="Calibration",
            )
        ]
        history_payload = [
            {"role": "user", "content": "Tell me about the lidar array."},
            {"role": "assistant", "content": "It is described in maintenance.pdf [1]."},
        ]

    report["stress"] = bool(args.stress)
    report["evidenceBlocks"] = len(blocks_payload)
    report["historyTurns"] = len(history_payload)
    started = time.perf_counter()
    result = generate_conversation_answer(
        "What is the lidar calibration interval and what does the warranty cover?",
        blocks_payload,
        answer_format=AnswerFormat.coerce(args.marks),
        history=history_payload,
    )
    report["generation_seconds"] = round(time.perf_counter() - started, 2)
    report["answer"] = result.answer
    report["abstained"] = result.abstained
    report["verification"] = result.verification.summary()
    report["smi_used_mib_after_generation"] = smi_used_mib()
    report["status_after"] = conversation_model_status()

    allocator_peak = report["status_after"].get("vramPeakMiB")
    samples = [
        report.get("smi_used_mib_before"),
        report.get("smi_used_mib_after_load"),
        report.get("smi_used_mib_after_generation"),
    ]
    driver_peak = max((value for value in samples if value is not None), default=None)
    budget = budget_verdict(allocator_peak, driver_peak, VRAM_CEILING_MIB)
    report["budget"] = budget

    print(json.dumps(report, indent=2))
    if budget["withinCeiling"] is False:
        print(
            f"\nOVER BUDGET: peak {budget['peakUsedMib']:.0f} MiB "
            f"({budget['peakSource']}) exceeds the {VRAM_CEILING_MIB:.0f} MiB ceiling."
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
