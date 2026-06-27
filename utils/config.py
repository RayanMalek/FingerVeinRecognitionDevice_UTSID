# Central configuration — edit here, changes propagate everywhere.

# Finger ROI in the raw camera frame (x0, y0, x1, y1)
ROI_X0 = 360
ROI_Y0 = 205
ROI_X1 = 925
ROI_Y1 = 490

ROI_W = ROI_X1 - ROI_X0   # 565
ROI_H = ROI_Y1 - ROI_Y0   # 285

# Downscale factor applied to the cropped ROI before vein extraction.
# 1.0 = full resolution. Lower = much faster MaximumCurvature (cost scales with
# pixel count) at the cost of coarser veins. MUST be identical for every template
# you compare (different-sized templates can't be matched), so changing it means
# regenerating ALL templates. 0.5 ≈ 3-4x faster on the Pi.
PREPROCESS_SCALE = 1.0

# Miura match search window 
# = max finger shift to search, in pixels, scaled with
# PREPROCESS_SCALE so it stays physically equivalent on downscaled templates.
# Base 85 vertical / 42 horizontal: demo.m used 100/50 on UTFVD's 340x648 frame
# (~29% H / ~7.7% W); the same proportion on UTSID's 285x565 full-res frame is
# ~85/42. Empirically tuned on G1-G3 (EER minimum 3.67% at 85/42, flat basin
# 80-95; the literal 100/50 gives 4.56%, below-75 degrades sharply).
MATCH_CH = max(1, int(round(85 * PREPROCESS_SCALE)))
MATCH_CW = max(1, int(round(80 * PREPROCESS_SCALE)))

# Miura match dilation tolerance (px): both binary templates are thickened by this
# radius before correlating, so veins misregistered by up to ~2*MATCH_DILATION px still
# overlap. 0 = exact (original). Best on the 6-participant cohort: 2 (pooled EER 1.81%
# vs 4.75% at 0); 3 raises impostors. Rescues sparse fingers (ring/index) most.
MATCH_DILATION = 0

# Miura match rotation search: try probe rotations of -MATCH_ROT_MAX..+MATCH_ROT_MAX
# degrees (in MATCH_ROT_STEP steps) on top of the translation search, keeping the best.
# Absorbs the few-degree residual finger tilt Huang under-corrects. 0 = off (default,
# until validated on the cohort). Costs ~(2*ROT_MAX/ROT_STEP + 1)x the match work.
MATCH_ROT_MAX  = 0
MATCH_ROT_STEP = 2

# Miura match alignment criterion. The published algorithm picks the shift with the
# most RAW vein overlap, then normalises once. That can park the model on a dense
# patch of the probe (lots of coincidental overlaps, large per-window pixel count)
# whose big denominator crushes the reported ratio — so a genuine pair lands far from
# its true alignment and scores low (seen on rail-dominated G3 middle fingers: the
# matcher chose dy=+38..+79 px when the correct shift was dy~=0, recovering 3-9 pts).
# True = instead pick the shift with the best NORMALISED ratio (each candidate divided
# by its own probe-window pixel count via an integral image). False (default) = exact
# original behaviour, until validated on the cohort (ratio-argmax can also inflate
# impostor scores via sparse-window shifts, so it needs an EER check before adopting).
MATCH_RATIO_ARGMAX = True

# Edge-rail suppression. The bright finger-boundary edges (top + bottom "rails") are
# non-discriminative — every finger has them — so they hand IMPOSTORS spurious overlap
# and are the main reason impostor scores run high. This zeroes the top and bottom
# MATCH_EDGE_INSET fraction of each template's finger height before matching, forcing the
# score onto the distinctive interior veins. On G3 it drops the worst impostors hard
# (mean 34.6%->27.7% at 0.20) while leaving genuine almost flat (29.5%->29.8%), because
# rails are ratio-neutral for genuine (matched on both sides) but are an impostor's only
# overlap. 0.0 = off; too large a value eventually eats real interior veins on sparse
# fingers. Cohort sweep (dilation=2, ratio-argmax): EER 1.58%(0.0) -> 1.17%(0.15) ->
# 0.84%(0.20) -> 1.71%(0.25, over-trim). 0.20 is the knee: genuine mean stays flat
# (53.0->52.9%) while impostor mean falls (24.1->22.1%). 0.15 = conservative (more margin).
# OFF here because we instead suppress the rails at EXTRACTION via the [0,255] curvature
# scaling (CURVATURE_INPUT_SCALE in preprocessing) — the two are redundant, and edge_inset
# on top of [0,255] over-trims (EER 1.40% -> worse). See run_pipeline_experiment.py.
MATCH_EDGE_INSET = 0.0

# LED overexposure control (utils/led_control.adjust_leds_max_bright).
# Goal: push each band as bright as possible WITHOUT overexposing, where
# "overexposed" = pixels brighter than SAT_LEVEL. A band's PWM is raised until the
# fraction of its pixels above SAT_LEVEL would exceed SAT_BUDGET_FRAC.
# A band is ~70x285 ≈ 20k px, so 0.005 ≈ 100 px allowed > 250. Lower = dimmer/safer,
# higher = brighter/more clipping. Single knob; sweepable via sweep_targets.py.
SAT_LEVEL       = 250     # a pixel counts as "clipped" above this (reporting only)
# The metric is measured on the ROI crop inset vertically by this fraction (top AND
# bottom), so it reflects the finger interior and ignores the crop margins above/below
# the finger where direct LED light / finger-guide gaps leak bright pixels.
# 0.0 = whole crop; 0.15 = drop the top 15% and bottom 15% of rows.
SAT_ROI_INSET_FRAC = 0.15

# LED control drives each band's brightness to a TARGET, not a clipped-pixel CAP. A hard
# "keep pixels>250 under budget" cap is satisfiable by turning the light OFF, so it
# collapses to a dark image; a target does not. adjust_leds_max_bright raises each band
# until the BAND_TARGET_PCTL-th percentile of its finger pixels reaches BAND_TARGET_LEVEL:
# that share of the band sits just below clipping (bright, good vein contrast) while only
# the top (100-PCTL)% — specular / thin-spot highlights — is allowed to clip, which bounds
# overexposure by construction. A band flooded by a neighbour just reaches the target at
# lower PWM, so it never goes dark.
# Lower LEVEL or PCTL -> dimmer / less clipping; higher -> brighter / more clipping.
BAND_TARGET_PCTL  = 98    # control this percentile of each band's finger pixels...
BAND_TARGET_LEVEL = 240   # ...and drive it to this grey level (0-255)
