"""
Profile the compare-tab processing pipeline on the Pi, stage by stage, so you
can see exactly where the time goes (no camera/finger needed — uses a saved
lit/dark pair from data/).

Run on the Pi:
    python3 profile_pipeline.py
    python3 profile_pipeline.py path/to/xxx_lit.png   # optional explicit pair
"""

# allow running from any cwd: put the repo root on sys.path
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys
import os
import glob
import time
import numpy as np
import cv2
from PIL import Image, ImageOps

from data_processing.preprocessing import preprocess, Device
from data_processing.lee_region import lee_region
from data_processing.huang_normalise import huang_normalise
from Miura.MaximumCurvature import MaximumCurvature
from Miura.MiuraMatch import MiuraMatch


def timed(label, fn):
    s = time.perf_counter()
    r = fn()
    ms = (time.perf_counter() - s) * 1000
    print(f"  {label:30s} {ms:9.1f} ms")
    return r, ms


def find_pair():
    if len(sys.argv) > 1:
        lit = sys.argv[1]
    else:
        lits = sorted(glob.glob("data/**/*_lit.png", recursive=True))
        if not lits:
            return None, None
        lit = lits[0]
    dark = lit.replace("_lit.png", "_dark.png")
    return lit, (dark if os.path.exists(dark) else None)


def main():
    lit_path, dark_path = find_pair()
    if lit_path is None:
        print("No *_lit.png found under data/. Pass a path explicitly.")
        return
    print(f"lit : {lit_path}")
    print(f"dark: {dark_path}\n")

    mc = MaximumCurvature()
    total = 0.0

    lit_img  = Image.open(lit_path)
    dark_img = Image.open(dark_path) if dark_path else None

    print("STAGE TIMINGS")
    lit_pre,  ms = timed("preprocess(lit)",  lambda: preprocess(lit_img,  Device.UTSID)); total += ms
    if dark_img is not None:
        dark_pre, ms = timed("preprocess(dark)", lambda: preprocess(dark_img, Device.UTSID)); total += ms
    else:
        dark_pre = None

    arr  = np.array(ImageOps.grayscale(lit_pre))
    darr = np.array(ImageOps.grayscale(dark_pre)) if dark_pre is not None else arr

    (region, edges), ms = timed("lee_region (ROI)",
        lambda: lee_region(darr, 20, 40, border_type=cv2.BORDER_REPLICATE, invert_mask=True)); total += ms

    im = arr.astype(np.float64) / 255.0
    (norm_out), ms = timed("huang_normalise",
        lambda: huang_normalise(im, region, edges, fitter='robustfit')); total += ms
    imn, regionn = norm_out[0], norm_out[1]

    # MaximumCurvature broken into its 4 internal steps
    kappa, ms = timed("MaxCurv.detect_valleys",   lambda: mc.detect_valleys(imn, regionn));     total += ms
    V,     ms = timed("MaxCurv.eval_vein_probs",  lambda: mc.eval_vein_probabilities(kappa));   total += ms
    Cd,    ms = timed("MaxCurv.connect_centres",  lambda: mc.connect_centres(V));               total += ms
    veins_raw = np.amax(Cd, axis=2)
    templ, ms = timed("MaxCurv.binarise",         lambda: mc.binarise(veins_raw));              total += ms

    templ_bin = (templ > 0).astype(np.float64)
    from utils.config import MATCH_CH, MATCH_CW, MATCH_DILATION
    matcher = MiuraMatch(ch=MATCH_CH, cw=MATCH_CW, dilation=MATCH_DILATION)
    _, ms = timed("MiuraMatch.score (1 pair)",    lambda: matcher.score(model=templ_bin, probe=templ_bin)); total += ms

    print(f"\n  {'TOTAL (one template + 1 match)':30s} {total:9.1f} ms  ({total/1000:.1f} s)")
    print("\nThe biggest line is your bottleneck. (preprocess+lee+huang+MaxCurv = one")
    print(" SET-AS-TEMPLATE; a PROBE does that again + the match.)")


if __name__ == "__main__":
    main()
