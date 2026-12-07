"""Shorts-V2 v1.0 Standalone Multi-Agent Comedy Shorts Studio Harness.

9 standalone divisions, 20 craft cells, 5 cross-team councils, TypeSafe Jev 95+ Gates
(Gate 1A Hook Lab, Gate 1B Comedy Script, Gate 2 Multimodal Visual Parity),
YPP Transformative Gate, VoxCPM2 Voice Cloning, and Independent Watch-and-Listen QA.
"""

from shorts_v2.harness.council import CouncilAuditor
from shorts_v2.harness.japanese_qa import evaluate_japanese_native_qa
from shorts_v2.harness.jev_gates import (
    evaluate_hook_gate_1a,
    evaluate_script_gate_1b,
    evaluate_video_gate_2,
)
from shorts_v2.harness.registry import COUNCILS, DIVISIONS
from shorts_v2.harness.runner import StudioHarness

__all__ = [
    "COUNCILS",
    "DIVISIONS",
    "CouncilAuditor",
    "StudioHarness",
    "evaluate_hook_gate_1a",
    "evaluate_japanese_native_qa",
    "evaluate_script_gate_1b",
    "evaluate_video_gate_2",
]
