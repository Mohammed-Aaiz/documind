"""The VRAM measurement script's budget verdict.

The script reports numbers; whether a run is *acceptable* is this decision, and
it must be impossible to read an over-budget run as a pass.  These tests pin
that decision (3.0 GiB ceiling) without running a model or needing a GPU.

Measured inputs are deliberately kept as arguments: no torch import, no
``nvidia-smi`` call, no weights.
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import scripts.measure_conversation_vram as measure  # noqa: E402
from generation.causal import VRAM_CEILING_MIB  # noqa: E402

CEILING = 3000.0


def test_the_ceiling_is_three_gigabytes():
    assert VRAM_CEILING_MIB == CEILING


def test_a_driver_peak_above_the_ceiling_fails():
    verdict = measure.budget_verdict(1156.0, 3001, CEILING)
    assert verdict["withinCeiling"] is False
    assert verdict["peakUsedMib"] == 3001
    assert verdict["peakSource"] == "nvidia-smi"


def test_a_driver_peak_at_the_ceiling_passes():
    assert measure.budget_verdict(900.0, 3000, CEILING)["withinCeiling"] is True


def test_the_allocator_peak_is_used_when_the_driver_cannot_be_sampled():
    verdict = measure.budget_verdict(3100.0, None, CEILING)
    assert verdict["peakSource"] == "torch.cuda.max_memory_allocated"
    assert verdict["peakUsedMib"] == 3100.0
    assert verdict["withinCeiling"] is False


def test_the_driver_figure_wins_over_a_flattering_allocator_peak():
    # The allocator figure omits the CUDA context and bitsandbytes kernels, so a
    # run cannot be passed on it when the driver says otherwise.
    verdict = measure.budget_verdict(1156.0, 1275, CEILING)
    assert verdict["peakUsedMib"] == 1275
    assert verdict["withinCeiling"] is True


def test_nothing_measured_is_reported_as_unmeasured_not_as_a_pass():
    verdict = measure.budget_verdict(None, None, CEILING)
    assert verdict["withinCeiling"] is None
    assert verdict["peakUsedMib"] is None
