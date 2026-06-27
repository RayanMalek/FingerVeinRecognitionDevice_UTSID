"""Standalone Miura match test.

Given two binary vein images — a template (enrolled finger) and an input
(probe to be matched) — computes the match score using MiuraMatch.

Inputs must be binary PNGs (0/1 or 0/255 — they're thresholded at 127).
Typically these come from earlier in the pipeline (binarized output of
MaximumCurvature, e.g., 09_template.png from preprocessing.py or
binary_veins.png from miura_only.py).

Run from the UTFVD-E directory:
    python3 -m data_processing.match_test

Argument order matches demo.m's `butMatch_Callback`:
    score = miura_match(I=template, R=captured, cw=50, ch=100)
which in MiuraMatch.score(model, probe) terms means:
    model=input(captured), probe=template
The score is in [0, 0.5]. Multiply by 200 to get a percentage.
"""
import numpy as np
from PIL import Image
from Miura.MiuraMatch import MiuraMatch

# ---- configure here ----
# To sanity-check the script, leave both pointed at the same file; the score
# should come back near 0.5 (≈100%). For a real comparison, change one of them.
TEMPLATE_PATH = "/Users/rayanmalek/Documents/THESIS/Test/p1_LH-index_G3_S1_C1_lit/09_template.png"
INPUT_PATH    = "/Users/rayanmalek/Documents/THESIS/Test/test_LH-index_G3_S1_C2_lit/09_template.png "
from utils.config import MATCH_CH as CH, MATCH_CW as CW, MATCH_DILATION as DIL   # scaled with PREPROCESS_SCALE


def load_binary(path):
    """Load a PNG as a binary 0/1 float64 array (vein = 1, background = 0)."""
    arr = np.array(Image.open(path).convert('L'))
    return (arr > 127).astype(np.float64)


# 1. Load both binary vein images
template_bin = load_binary(TEMPLATE_PATH)
input_bin    = load_binary(INPUT_PATH)

print(f"[INFO] Template shape: {template_bin.shape}, vein pixels: {int(template_bin.sum())}")
print(f"[INFO] Input shape:    {input_bin.shape}, vein pixels: {int(input_bin.sum())}")

# 2. Sanity check: both must be the same shape (Miura match has no scale handling)
if template_bin.shape != input_bin.shape:
    raise ValueError(
        f"Template and input shape mismatch: {template_bin.shape} vs {input_bin.shape}. "
        "MiuraMatch has no scale handling — both images must be the same size."
    )

# 3. Run the matcher (model=input/captured, probe=template — matches demo.m's call order)
matcher = MiuraMatch(ch=CH, cw=CW, dilation=DIL)
score, t0, s0 = matcher.score(model=input_bin, probe=template_bin)

# 4. Report
print(f"[INFO] Match score: {score:.4f}  ({score * 200:.2f}%)")
print(f"[INFO] Best alignment offset: t0={t0}, s0={s0}")
print(f"[INFO] Search range: ±{CH} px vertical, ±{CW} px horizontal")
