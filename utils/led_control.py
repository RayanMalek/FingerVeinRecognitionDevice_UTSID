"""
Per-LED feedback illumination control for the UTFVD-E device.

Device: 16 LEDs (8 left side + 8 right side), controlled by a TLC5940 board
        at I2C address 0x04 via read_write.set_channel.

Strategy: treat each left+right LED at the same axial position as one pair.
          8 pairs → 8 column bands of the finger image. Tune each pair's PWM
          until its band's mean grey level reaches the target.

PWM range: 0–4095 (12-bit TLC5940).
Channel map: right LEDs on channels 0–7 (0=wrist, 7=fingertip),
             left LEDs on channels 8–15 (8=wrist, 15=fingertip).
             Pair i = right channel i + left channel i+8.
"""

import time
import numpy as np
import utils.read_write as rw


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

NUM_PAIRS = 8

PWM_MAX  = 4095   # 12-bit TLC5940 ceiling
PWM_STEP = 200    # increment per feedback step
PWM_INIT = 1500   # starting value before tuning

# (right_channel, left_channel) per axial position along the finger.
# Channels 0–7  = right side, 0 = wrist end, 7 = fingertip.
# Channels 8–15 = left side,  8 = wrist end, 15 = fingertip.
CHANNEL_MAP = [(7 - i, 15 - i) for i in range(NUM_PAIRS)]

# Uniform target mean grey level (0–255) for pairs 1–7; pair 0 (fingertip) disabled.
GREY_TARGET_LEVEL = 120
GREY_TARGET = [0] + [GREY_TARGET_LEVEL] * (NUM_PAIRS - 1)
GREY_TOL    = 0.20   # ±20% tolerance
PAUSE_TIME  = 0.05   # seconds between setting LEDs and capturing

# No-saturation algorithm: reduce each pair until band max pixel < MAX_PIXEL_TARGET
MAX_PIXEL_TARGET = 235   # headroom below 255 — change to tune brightness

# Finger ROI inside the 1280x800 frame: (x0, y0, x1, y1)
# Must match the crop in data_processing/preprocessing.py preprocess().
from utils.config import (ROI_X0, ROI_Y0, ROI_X1, ROI_Y1, SAT_LEVEL,
                          SAT_ROI_INSET_FRAC, BAND_TARGET_PCTL, BAND_TARGET_LEVEL)
IMG_ROI = (ROI_X0, ROI_Y0, ROI_X1, ROI_Y1)


# ---------------------------------------------------------------------------
# LED control — uses read_write (same as the slider)
# ---------------------------------------------------------------------------

def _set_pair(pair_idx: int, pwm: int) -> None:
    """Set both channels of one LED pair to the same PWM value."""
    left_ch, right_ch = CHANNEL_MAP[pair_idx]
    for addr in rw.LED_BOARD_ADDRESSES:
        rw.set_channel(addr, left_ch,  pwm)
        time.sleep(rw.INTER_WRITE_DELAY_S)
        rw.set_channel(addr, right_ch, pwm)
        time.sleep(rw.INTER_WRITE_DELAY_S)


def _send_all(pwm_values: list[int]) -> None:
    """Push a PWM value to every pair."""
    for i, pwm in enumerate(pwm_values):
        _set_pair(i, pwm)


def turn_off_all() -> list[int]:
    """Zero all LEDs and return a zero-filled PWM list."""
    rw.send_to_arduino(0)
    return [0] * NUM_PAIRS


def restore_leds(pwm_values: list[int]) -> None:
    """Restore all LED pairs to a previously saved PWM list."""
    _send_all(pwm_values)


# ---------------------------------------------------------------------------
# Grey-level measurement
# ---------------------------------------------------------------------------

def _column_band_means(frame: np.ndarray, roi: tuple = IMG_ROI,
                       inset_frac: float = 0.0) -> list[float]:
    """
    Crop the frame to the finger ROI, split into NUM_PAIRS equal column bands,
    return the mean grey level of each band. inset_frac > 0 trims the top and bottom
    of the crop (finger interior only, like the saturation metric).
    """
    gray    = frame if frame.ndim == 2 else np.mean(frame, axis=2)
    x0, y0, x1, y1 = roi
    m       = int(round((y1 - y0) * inset_frac))
    cropped = gray[y0 + m : y1 - m, x0:x1]
    w       = cropped.shape[1]
    step    = w // NUM_PAIRS
    return [
        float(np.mean(cropped[:, i * step : (i + 1) * step if i < NUM_PAIRS - 1 else w]))
        for i in range(NUM_PAIRS)
    ]


def _column_band_maxes(frame: np.ndarray, roi: tuple = IMG_ROI) -> list[float]:
    """Max pixel value per column band — used for no-saturation adjustment."""
    gray    = frame if frame.ndim == 2 else np.mean(frame, axis=2)
    x0, y0, x1, y1 = roi
    cropped = gray[y0:y1, x0:x1]
    w       = cropped.shape[1]
    step    = w // NUM_PAIRS
    return [
        float(np.max(cropped[:, i * step : (i + 1) * step if i < NUM_PAIRS - 1 else w]))
        for i in range(NUM_PAIRS)
    ]


def _column_band_sat_fracs(frame: np.ndarray, roi: tuple = IMG_ROI,
                           sat_level: int = SAT_LEVEL,
                           inset_frac: float = SAT_ROI_INSET_FRAC) -> list[float]:
    """
    Fraction of pixels brighter than sat_level per column band — the overexposure
    metric driven by adjust_leds_max_bright. Measured on the live combined frame so
    it already includes every pair's crosstalk contribution.

    The ROI crop is inset vertically by inset_frac (top AND bottom) so the count
    reflects the finger interior and ignores the crop margins above/below the finger,
    where direct LED light / finger-guide gaps leak bright pixels that aren't finger.
    """
    gray    = frame if frame.ndim == 2 else np.mean(frame, axis=2)
    x0, y0, x1, y1 = roi
    m       = int(round((y1 - y0) * inset_frac))
    cropped = gray[y0 + m : y1 - m, x0:x1]
    w       = cropped.shape[1]
    step    = w // NUM_PAIRS
    return [
        float(np.mean(cropped[:, i * step : (i + 1) * step if i < NUM_PAIRS - 1 else w]
                      > sat_level))
        for i in range(NUM_PAIRS)
    ]


def _column_band_pctls(frame: np.ndarray, roi: tuple = IMG_ROI,
                       pctl: float = BAND_TARGET_PCTL,
                       inset_frac: float = SAT_ROI_INSET_FRAC) -> list[float]:
    """
    The pctl-th percentile grey level per column band — the brightness quantity driven
    by adjust_leds_max_bright. Measured on the live combined frame (includes crosstalk)
    over the finger-interior inset of the ROI. Using a high percentile (not the max or a
    >250 count) makes it robust to a handful of specular / thin-spot hot pixels: those
    sit above the percentile and don't drag the control around.
    """
    gray    = frame if frame.ndim == 2 else np.mean(frame, axis=2)
    x0, y0, x1, y1 = roi
    m       = int(round((y1 - y0) * inset_frac))
    cropped = gray[y0 + m : y1 - m, x0:x1]
    w       = cropped.shape[1]
    step    = w // NUM_PAIRS
    return [
        float(np.percentile(
            cropped[:, i * step : (i + 1) * step if i < NUM_PAIRS - 1 else w], pctl))
        for i in range(NUM_PAIRS)
    ]


def band_report(frame: np.ndarray, roi: tuple = IMG_ROI,
                pctl: float = BAND_TARGET_PCTL, sat_level: int = SAT_LEVEL,
                inset_frac: float = SAT_ROI_INSET_FRAC):
    """
    Per-band (mean, pctl-percentile, >sat_level count) over the finger-interior inset of
    the ROI — for the manual LED CTRL readout so you can watch brightness while moving
    the sliders and learn good PWM values. All three are computed on the same finger
    region the auto-adjust controls. Returns (means, pctls, counts), each length NUM_PAIRS.
    """
    gray    = frame if frame.ndim == 2 else np.mean(frame, axis=2)
    x0, y0, x1, y1 = roi
    m       = int(round((y1 - y0) * inset_frac))
    crop    = gray[y0 + m : y1 - m, x0:x1]
    w       = crop.shape[1]
    step    = w // NUM_PAIRS
    means, pctls, counts = [], [], []
    for i in range(NUM_PAIRS):
        band = crop[:, i * step : (i + 1) * step if i < NUM_PAIRS - 1 else w]
        means.append(float(band.mean()))
        pctls.append(float(np.percentile(band, pctl)))
        counts.append(int((band > sat_level).sum()))
    return means, pctls, counts


# ---------------------------------------------------------------------------
# Feedback loop
# ---------------------------------------------------------------------------

def adjust_leds(
    capture_fn,
    grey_target: list  = None,
    grey_tol:    float = GREY_TOL,
    pwm_max:     int   = PWM_MAX,
    pwm_step:    int   = PWM_STEP,
    pause_time:  float = PAUSE_TIME,
    roi:         tuple = IMG_ROI,
) -> list[int]:
    """
    Tune each LED pair so its column band reaches the target grey level.

    Visits pairs in alternating outer→inner order [7,0,6,1,5,2,4,3] to minimise
    crosstalk — stabilises the most separated pairs first.

    Args:
        capture_fn:   no-arg callable returning an np.ndarray frame
        grey_target:  per-pair target grey (0–255); defaults to GREY_TARGET
        grey_tol:     fractional tolerance (0.20 = ±20%)
        pwm_max:      PWM ceiling (default 4095)
        pwm_step:     PWM increment per step (default 200)
        pause_time:   seconds between LED update and frame capture
        roi:          (x0, y0, x1, y1) finger crop within the full frame

    Returns:
        list of 8 final PWM values, one per pair
    """
    if grey_target is None:
        grey_target = GREY_TARGET

    order = [i for pair in zip(range(NUM_PAIRS - 1, NUM_PAIRS // 2 - 1, -1),
                                range(NUM_PAIRS // 2))
               for i in pair]

    pwms = [min(PWM_INIT, pwm_max)] * NUM_PAIRS
    _send_all(pwms)
    time.sleep(pause_time)

    print("Adjusting LED illumination...")

    for pair_idx in order:
        target = grey_target[pair_idx]
        lo, hi = target * (1 - grey_tol), target * (1 + grey_tol)
        print(f"  Pair {pair_idx}  target={target} ...", end="", flush=True)

        while True:
            time.sleep(pause_time)
            mgi = _column_band_means(capture_fn(), roi)[pair_idx]

            if mgi < target:
                pwms[pair_idx] = min(pwms[pair_idx] + pwm_step, pwm_max)
            else:
                pwms[pair_idx] = max(pwms[pair_idx] - pwm_step, 0)

            _set_pair(pair_idx, pwms[pair_idx])

            if pwms[pair_idx] in (0, pwm_max) or lo < mgi < hi:
                print(f" done  pwm={pwms[pair_idx]}  grey={mgi:.1f}")
                break

    finals = _column_band_means(capture_fn(), roi)
    print(f"\nFinal grey levels: {[f'{v:.1f}' for v in finals]}")
    print(f"Mean={np.mean(finals):.1f}  Std={np.std(finals):.1f}")

    return pwms


# ---------------------------------------------------------------------------
# Crosstalk-aware global adjustment (demo.m newIC.m approach, ported)
# ---------------------------------------------------------------------------

QP_SWEEP_LEVELS = (1000, 2000, 3000)   # PWM probe levels for the transfer matrix
QP_REFINE_ITERS = 2                    # measure-and-correct passes after the solve


def adjust_leds_qp(
    capture_fn,
    target:    float = None,
    roi:       tuple = IMG_ROI,
    sweep:     tuple = QP_SWEEP_LEVELS,
    refine:    int   = QP_REFINE_ITERS,
    pause_time: float = PAUSE_TIME,
) -> list[int]:
    """
    Crosstalk-aware LED tuning, modelled on demo.m's newIC.m.

    1. Build a transfer matrix M (8 bands × active pairs): probe each pair alone
       at several PWM levels and linear-fit how it brightens every band. This
       captures crosstalk — each LED spills light into neighbouring bands.
    2. Solve the bounded least-squares problem  min ||M·pwm + b − T||²  (a QP)
       for the PWM vector that drives ALL bands to target T at once, where b is
       the ambient (LEDs-off) band level.
    3. Refine: measure actual bands, solve M·Δ = (T − measured) for a bounded
       correction, repeat a couple of times to absorb model error.

    Pair 0 (and any pair with GREY_TARGET == 0) is held at 0.
    target defaults to GREY_TARGET_LEVEL.
    """
    from scipy.optimize import lsq_linear

    T = float(GREY_TARGET_LEVEL if target is None else target)
    active = [i for i in range(NUM_PAIRS) if GREY_TARGET[i] > 0]
    print(f"Adjusting LEDs (QP / crosstalk-aware, target={T:.0f}, pairs={active})...")

    # --- ambient baseline (all LEDs off) ---
    turn_off_all()
    time.sleep(pause_time)
    b = np.array(_column_band_means(capture_fn(), roi))   # 8 band levels at pwm=0

    # --- transfer matrix M: band k brightness per unit PWM of pair j ---
    M = np.zeros((NUM_PAIRS, len(active)))
    levels = np.array([0] + list(sweep), dtype=float)
    for col, j in enumerate(active):
        meas = []
        for lv in levels:
            _set_pair(j, int(lv))
            time.sleep(pause_time)
            meas.append(_column_band_means(capture_fn(), roi))
        _set_pair(j, 0)
        meas = np.array(meas)                              # (n_levels, 8)
        for k in range(NUM_PAIRS):
            M[k, col] = np.polyfit(levels, meas[:, k], 1)[0]   # slope only

    # --- global solve: target the LED CONTRIBUTION, not absolute brightness ---
    # Solve M·x ≈ T (LED-only transillumination = T), ignoring the ambient
    # baseline b. The LEDs then deliver the same transillumination regardless of
    # how much ambient leaks in (key for big-aperture guides where ambient varies
    # session to session). Absolute lit level will be ~ b + T.
    rhs = np.full(NUM_PAIRS, T)
    sol = lsq_linear(M, rhs, bounds=(0, PWM_MAX))
    pwms = [0] * NUM_PAIRS
    for col, j in enumerate(active):
        pwms[j] = int(round(sol.x[col]))
    _send_all(pwms)

    # --- refinement passes ---
    for _ in range(refine):
        time.sleep(pause_time)
        g = np.array(_column_band_means(capture_fn(), roi))
        # measured LED contribution = absolute g minus ambient baseline b
        resid = np.full(NUM_PAIRS, T) - (g - b)
        cur = np.array([pwms[j] for j in active], dtype=float)
        lo  = -cur                      # so pwm + delta stays >= 0
        hi  = PWM_MAX - cur             # and <= PWM_MAX
        d   = lsq_linear(M, resid, bounds=(lo, hi)).x
        for col, j in enumerate(active):
            pwms[j] = int(round(cur[col] + d[col]))
        _send_all(pwms)

    finals = np.array(_column_band_means(capture_fn(), roi))
    led = finals - b                      # LED-only contribution (what we target)
    print(f"Final grey levels (absolute): {[f'{v:.1f}' for v in finals]}")
    print(f"LED contribution (target={T:.0f}): {[f'{v:.1f}' for v in led]}")
    print(f"Absolute Mean={np.mean(finals):.1f}  LED Mean={np.mean(led):.1f}  "
          f"LED Std={np.std(led):.1f}")
    sat = int((finals >= 250).sum())
    if sat:
        print(f"[WARN] {sat} band(s) near saturation (>=250) — lower GREY_TARGET_LEVEL")
    print(f"PWMs: {pwms}")
    return pwms


def adjust_leds_no_sat(
    capture_fn,
    max_pixel_target: int  = MAX_PIXEL_TARGET,
    pwm_max:          int  = PWM_MAX,
    pwm_step:         int  = PWM_STEP,
    pause_time:       float = PAUSE_TIME,
    roi:              tuple = IMG_ROI,
) -> list[int]:
    """
    Reduce each LED pair until no pixel in its column band exceeds
    max_pixel_target (default 220). Guarantees zero saturated pixels.

    Visits pairs in alternating outer→inner order [7,0,6,1,5,2,4,3].
    Pair 0 is skipped if GREY_TARGET[0] == 0 (disabled).
    """
    order = [i for pair in zip(range(NUM_PAIRS - 1, NUM_PAIRS // 2 - 1, -1),
                                range(NUM_PAIRS // 2))
               for i in pair]

    pwms = [min(PWM_INIT, pwm_max)] * NUM_PAIRS
    # disable pair 0 if target is 0
    if GREY_TARGET[0] == 0:
        pwms[0] = 0
    _send_all(pwms)
    time.sleep(pause_time)

    print(f"Adjusting LEDs (no-saturation, target max={max_pixel_target})...")

    for pair_idx in order:
        if GREY_TARGET[pair_idx] == 0:
            pwms[pair_idx] = 0
            _set_pair(pair_idx, 0)
            print(f"  Pair {pair_idx}  disabled")
            continue

        print(f"  Pair {pair_idx} ...", end="", flush=True)

        while True:
            time.sleep(pause_time)
            band_max = _column_band_maxes(capture_fn(), roi)[pair_idx]

            if band_max > max_pixel_target:
                pwms[pair_idx] = max(pwms[pair_idx] - pwm_step, 0)
                _set_pair(pair_idx, pwms[pair_idx])
            else:
                print(f" done  pwm={pwms[pair_idx]}  max={band_max:.0f}")
                break

            if pwms[pair_idx] == 0:
                print(f" done (at 0)  max={band_max:.0f}")
                break

    finals_max  = _column_band_maxes(capture_fn(), roi)
    finals_mean = _column_band_means(capture_fn(), roi)
    print(f"\nFinal max  pixels: {[f'{v:.0f}' for v in finals_max]}")
    print(f"Final mean pixels: {[f'{v:.1f}' for v in finals_mean]}")
    sat = sum(1 for v in finals_max if v >= 255)
    print(f"Saturated bands: {sat}  (target: 0)")

    return pwms


# ---------------------------------------------------------------------------
# Max-brightness, overexposure-limited adjustment (Approach A)
# ---------------------------------------------------------------------------

BS_TOL       = 32    # binary-search resolution in PWM units (~7 captures/pair)
SETTLE_ITERS = 15    # max settle passes (each binary-searches over-budget bands down)


def _max_pwm_for_target(pair, watch_band, hi, level, pctl, capture_fn,
                        roi, inset_frac, pause_time):
    """
    Largest PWM in [0, hi] for `pair` that keeps `watch_band`'s pctl-percentile grey at
    or below `level`, measured on the live COMBINED frame (so every other pair's
    crosstalk is included). Leaves `pair` set to the returned value.

    Used to raise a band to the brightness target (watch_band == pair, hi == PWM_MAX)
    and to trim an overshoot back down (hi == current PWM). Percentile is monotonic in
    PWM, so the binary search is well-defined.
    """
    lo = 0
    while hi - lo > BS_TOL:
        mid = (lo + hi) // 2
        _set_pair(pair, mid)
        time.sleep(pause_time)
        if _column_band_pctls(capture_fn(), roi, pctl, inset_frac)[watch_band] <= level:
            lo = mid
        else:
            hi = mid
    _set_pair(pair, lo)
    return lo


def adjust_leds_max_bright(
    capture_fn,
    level:      int   = BAND_TARGET_LEVEL,
    pctl:       float = BAND_TARGET_PCTL,
    roi:        tuple = IMG_ROI,
    inset_frac: float = SAT_ROI_INSET_FRAC,
    pause_time: float = PAUSE_TIME,
    pwm_max:    int   = PWM_MAX,
) -> list[int]:
    """
    Brighten each LED pair so its band is well-exposed without washing out: raise it
    until the `pctl`-th percentile of its finger pixels reaches `level` (just below
    clipping). The top (100-pctl)% — specular / thin-spot highlights — is allowed to
    clip; everything below stays bright with good vein contrast.

    This is a brightness TARGET, not a clipped-pixel cap. A cap is satisfiable by turning
    the light off (collapsing to a dark image); a target is not — a band flooded by a
    neighbour's crosstalk simply reaches `level` at lower PWM, so no band ever goes dark.

    Crosstalk-aware: the percentile is measured on the live COMBINED frame (all pairs on)
    over the finger-interior inset, with a raise-then-settle loop (percentile is monotonic
    in every PWM, so settling converges):
      1. RAISE  - per pair (outer->inner order, active pairs), raise to percentile==level.
      2. SETTLE - a later pair's spill can push an earlier band above level; trim that
                  band's OWN pair back down. Lowering only reduces it, so this converges.
                  A band left above level with its own pair already at 0 is lit by a
                  neighbour — it stays bright, so it's left as is (never zeroed).

    Pair 0 (GREY_TARGET == 0) is held at 0. Returns the 8 final PWM values.
    """
    active = [i for i in range(NUM_PAIRS) if GREY_TARGET[i] > 0]
    order  = [i for pair in zip(range(NUM_PAIRS - 1, NUM_PAIRS // 2 - 1, -1),
                                range(NUM_PAIRS // 2))
                for i in pair]
    order  = [i for i in order if i in active]

    print(f"Adjusting LEDs (max-bright, target p{pctl:.0f}={level}, pairs={active})...")

    pwms = [0] * NUM_PAIRS
    _send_all(pwms)
    time.sleep(pause_time)

    # --- RAISE pass: each pair up to the brightness target on the combined frame ---
    for j in order:
        pwms[j] = _max_pwm_for_target(j, j, pwm_max, level, pctl,
                                      capture_fn, roi, inset_frac, pause_time)
        print(f"  Pair {j}  raised to pwm={pwms[j]}")

    # --- SETTLE pass(es): trim only bands a neighbour pushed above target ---
    for it in range(SETTLE_ITERS):
        time.sleep(pause_time)
        p    = _column_band_pctls(capture_fn(), roi, pctl, inset_frac)
        over = [j for j in active if p[j] > level and pwms[j] > 0]
        if not over:
            break
        for j in over:
            pwms[j] = _max_pwm_for_target(j, j, pwms[j], level, pctl,
                                          capture_fn, roi, inset_frac, pause_time)
        print(f"  Settle {it + 1}: trimmed {over}")

    # --- report ---
    final_frame = capture_fn()
    p       = _column_band_pctls(final_frame, roi, pctl, inset_frac)
    means   = _column_band_means(final_frame, roi)
    fracs   = _column_band_sat_fracs(final_frame, roi, SAT_LEVEL, inset_frac)
    inset_m = int(round((roi[3] - roi[1]) * inset_frac))
    band_px = ((roi[3] - roi[1]) - 2 * inset_m) * ((roi[2] - roi[0]) // NUM_PAIRS)
    counts  = [int(round(f * band_px)) for f in fracs]
    print(f"\nFinal p{pctl:.0f}/band:   {[f'{v:.0f}' for v in p]}  (target {level})")
    print(f"Final mean/band:   {[f'{v:.1f}' for v in means]}")
    print(f">{SAT_LEVEL} counts/band (clipped, finger): {counts}")

    # where do the >SAT_LEVEL pixels sit? the top/bottom margins aren't controlled.
    g = final_frame if final_frame.ndim == 2 else np.mean(final_frame, axis=2)
    roi_hot = g[roi[1]:roi[3], roi[0]:roi[2]] > SAT_LEVEL
    top_px  = int(roi_hot[:inset_m].sum())
    ctr_px  = int(roi_hot[inset_m:roi_hot.shape[0] - inset_m].sum())
    bot_px  = int(roi_hot[roi_hot.shape[0] - inset_m:].sum())
    print(f">{SAT_LEVEL} location: top-margin={top_px}  finger-centre={ctr_px}  "
          f"bottom-margin={bot_px}  (margins not controlled)")

    hot_bands = [j for j in active if p[j] > level]
    if hot_bands:
        print(f"[note] bands {hot_bands} sit above target (lit by neighbour crosstalk; "
              f"brighter, some extra clipping) — lower exposure if a band is too hot")
    print(f"PWMs: {pwms}")
    return pwms


# ---------------------------------------------------------------------------
# demo.m-style QP, auto-targeted to each guide's brightest clip-free level
# ---------------------------------------------------------------------------

# Probe levels for the transfer matrix, sampled low->high; probing of a pair STOPS once
# its own band passes PROBE_SAFE, so the linear fit stays in the sub-clip region (a
# big-aperture guide saturates at low PWM and would otherwise corrupt the matrix).
DEMO_SWEEP = (300, 600, 1000, 1500, 2200, 3200)
PROBE_SAFE = 170


def adjust_leds_demo(
    capture_fn,
    target:     float = GREY_TARGET_LEVEL,
    roi:        tuple = IMG_ROI,
    inset_frac: float = SAT_ROI_INSET_FRAC,
    sweep:      tuple = DEMO_SWEEP,
    refine:     int   = 2,
    pause_time: float = PAUSE_TIME,
) -> list[int]:
    """
    demo.m-style (newIC.m) crosstalk-aware LED tuning to a fixed uniform band-mean target.

    1. Build a transfer matrix M (probe each active pair, adaptive sub-clip sweep so a
       big-aperture guide doesn't saturate the calibration) + measure ambient b. The
       disabled fingertip band (pair 0) is excluded from the solve — it has no LED, so
       targeting it would distort the PWMs.
    2. Solve the bounded least-squares  M·pwm = target - b  for all active bands at once.
    3. Refine: measure, solve M·delta = (target - measured) for a bounded correction,
       repeat a couple of times to absorb model error.

    Drives every active band to the same mean (default GREY_TARGET_LEVEL = 120), measured
    over the finger inset. No clipping limit. Pair 0 stays at 0. Returns the 8 PWM values.
    """
    from scipy.optimize import lsq_linear

    active = [i for i in range(NUM_PAIRS) if GREY_TARGET[i] > 0]
    print(f"Adjusting LEDs (demo.m QP, target mean={target:.0f}, pairs={active})...")

    # --- ambient baseline + transfer matrix (active bands x active pairs, inset) ---
    turn_off_all()
    time.sleep(pause_time)
    b_all = np.array(_column_band_means(capture_fn(), roi, inset_frac))   # 8 ambient levels
    b_act = b_all[active]
    M     = np.zeros((len(active), len(active)))
    for col, j in enumerate(active):
        used, meas = [0.0], [b_all]                # start from the all-off ambient point
        for lv in sweep:                           # increasing levels, stop before clipping
            _set_pair(j, int(lv))
            time.sleep(pause_time)
            bands = _column_band_means(capture_fn(), roi, inset_frac)
            used.append(float(lv)); meas.append(bands)
            if bands[j] > PROBE_SAFE:              # own band nearing clip -> don't go higher
                break
        _set_pair(j, 0)
        used = np.array(used); meas = np.array(meas)
        for row, k in enumerate(active):
            M[row, col] = np.polyfit(used, meas[:, k], 1)[0]    # slope in the linear region

    # --- solve  M·pwm = target - b ---
    sol = lsq_linear(M, np.full(len(active), float(target)) - b_act, bounds=(0, PWM_MAX)).x
    pwms = [0] * NUM_PAIRS
    for col, j in enumerate(active):
        pwms[j] = int(round(sol[col]))
    _send_all(pwms)

    # --- refine: correct residual error a couple of times ---
    for _ in range(refine):
        time.sleep(pause_time)
        g   = np.array(_column_band_means(capture_fn(), roi, inset_frac))[active]
        cur = np.array([pwms[j] for j in active], dtype=float)
        d   = lsq_linear(M, np.full(len(active), float(target)) - g,
                         bounds=(-cur, PWM_MAX - cur)).x
        for col, j in enumerate(active):
            pwms[j] = int(round(cur[col] + d[col]))
        _send_all(pwms)

    # --- report (informational) ---
    final = capture_fn()
    means = _column_band_means(final, roi, inset_frac)
    p98   = _column_band_pctls(final, roi)
    print(f"Final mean/band: {[f'{v:.0f}' for v in means]}  (target {target:.0f})")
    print(f"Final p98/band:  {[f'{v:.0f}' for v in p98]}")
    print(f"PWMs: {pwms}")
    return pwms
