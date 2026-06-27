"""
Visualise low-scoring GENUINE pairs side by side so you can see WHY they match
poorly. The ROI on the DARK frame is the usual culprit, so each figure shows:
    row 0:  lit A            | lit B            | aligned overlay (R=A G=B)
    row 1:  dark+edges A      | dark+edges B     | (the ROI lee_region found)
    row 2:  template A        | template B       |

For a templates folder it scores every genuine pair (same participant + hand +
finger) and saves a figure for each pair at/below THRESHOLD.

Run on the Mac:
    python3 inspect_pairs.py                                   # default folder
    python3 inspect_pairs.py /path/to/Templates/UTSID/G1       # a specific guide
"""

# allow running from any cwd: put the repo root on sys.path
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys
import os
import glob
import itertools
import numpy as np
import cv2
import matplotlib.pyplot as plt
from PIL import Image, ImageOps
from Miura.MiuraMatch import MiuraMatch
from data_processing.lee_region import lee_region
from data_processing.preprocessing import preprocess, Device, DARK_HOTSPOT_CLIP
from data_processing.matching import score_pairs_parallel
from utils.config import (MATCH_CH, MATCH_CW, MATCH_DILATION, MATCH_RATIO_ARGMAX,
                          MATCH_EDGE_INSET, ROI_X0, ROI_Y0, ROI_X1, ROI_Y1)

# ── configure ────────────────────────────────────────────────────────────────
TEMPL_ROOT = "/Users/rayanmalek/Documents/THESIS/Templates/UTSID"  # holds G1/G2/G3
GUIDES     = ["G1", "G2", "G3"]   # processed when no folder arg is given
DATA_ROOT  = "/Users/rayanmalek/Documents/THESIS/Data/UTSID"  # to locate lit/dark images
THRESHOLD  = 0.08  # flag genuine pairs whose score is <= this (x200 = %)
IMPOSTOR_TOP_N = 5         # also save the N highest-scoring impostor pairs (false matches)
OUT_DIR    = "inspect_pairs"
# ─────────────────────────────────────────────────────────────────────────────


def identity(fn):
    # genuine = same participant + hand-finger (e.g. haris_LH-index)
    parts = os.path.splitext(fn)[0].split("_")
    return (parts[0], parts[1])


def load_templ(path):
    return (np.array(Image.open(path).convert("L")) > 127).astype(np.float64)


def find_data(fname):
    hits = glob.glob(os.path.join(DATA_ROOT, "**", fname), recursive=True)
    return hits[0] if hits else None


def lit_roi(lit_fname):
    p = find_data(lit_fname)
    if p is None:
        return None
    a = np.array(ImageOps.grayscale(Image.open(p)))
    return a[ROI_Y0:ROI_Y1, ROI_X0:ROI_X1]


def dark_with_edges(lit_fname):
    """Replicate generate_template's dark-frame ROI step and draw the edges,
    so you can see exactly what lee_region locked onto (the usual failure point)."""
    p = find_data(lit_fname.replace("_lit.png", "_dark.png"))
    if p is None:
        return None
    dark_arr = np.array(ImageOps.grayscale(preprocess(Image.open(p), Device.UTSID)))
    if DARK_HOTSPOT_CLIP is not None:                           # same hot-spot fill
        hot = dark_arr > DARK_HOTSPOT_CLIP
        if hot.any():
            h = dark_arr.shape[0]; m = max(1, int(h * 0.15))
            margins = np.concatenate([dark_arr[:m].ravel(), dark_arr[-m:].ravel()])
            clean = margins[margins <= DARK_HOTSPOT_CLIP]
            bg = float(np.median(clean)) if clean.size else float(np.median(dark_arr[~hot]))
            dark_arr = dark_arr.copy(); dark_arr[hot] = bg
            dark_arr = dark_arr.astype(np.uint8)
    _, edges = lee_region(dark_arr, 20, 40, border_type=cv2.BORDER_REPLICATE, invert_mask=True)
    rgb = np.stack([dark_arr] * 3, axis=-1).astype(np.uint8)
    h, w = dark_arr.shape
    for x in range(w):
        yu, yl = int(round(edges[0, x])), int(round(edges[1, x]))
        if 0 <= yu < h: rgb[yu, x] = [255, 0, 0]
        if 0 <= yl < h: rgb[yl, x] = [255, 0, 0]
    return rgb


def _show(ax, img, title, cmap=None):
    if img is None:
        ax.axis("off")
    else:
        ax.imshow(img, cmap=cmap)
    ax.set_title(title, fontsize=9)
    ax.set_xticks([]); ax.set_yticks([])


def shift_nowrap(a, dy, dx):
    """Translate `a` by (dy, dx) with zero padding (no circular wraparound)."""
    out = np.zeros_like(a)
    ys, ye = max(0, dy), min(a.shape[0], a.shape[0] + dy)
    xs, xe = max(0, dx), min(a.shape[1], a.shape[1] + dx)
    out[ys:ye, xs:xe] = a[ys - dy:ye - dy, xs - dx:xe - dx]
    return out


def save_pair_figure(templ_dir, out_dir, a, b, score, t0, s0, prefix=""):
    ta = load_templ(os.path.join(templ_dir, a))
    tb = load_templ(os.path.join(templ_dir, b))
    # Zero-padded shift (not np.roll) so veins pushed past the border disappear
    # instead of wrapping around and showing up as a phantom second copy.
    tb_al = shift_nowrap(tb, int(t0 - MATCH_CH), int(s0 - MATCH_CW))
    overlay = np.zeros((*ta.shape, 3))
    overlay[..., 0] = ta            # red = A
    overlay[..., 1] = tb_al         # green = B (yellow where they match)

    fig, ax = plt.subplots(3, 3, figsize=(13, 8))
    _show(ax[0, 0], lit_roi(a), "lit A", "gray")
    _show(ax[0, 1], lit_roi(b), "lit B", "gray")
    _show(ax[0, 2], overlay,    "overlay (R=A G=B)")
    _show(ax[1, 0], dark_with_edges(a), "dark+edges A (ROI)")
    _show(ax[1, 1], dark_with_edges(b), "dark+edges B (ROI)")
    ax[1, 2].axis("off"); ax[1, 2].set_xticks([]); ax[1, 2].set_yticks([])
    _show(ax[2, 0], ta, "template A", "gray")
    _show(ax[2, 1], tb, "template B", "gray")
    ax[2, 2].axis("off"); ax[2, 2].set_xticks([]); ax[2, 2].set_yticks([])

    tag = {"IMPOSTOR_": "WORST IMPOSTOR  ",
           "BEST_GENUINE_": "BEST GENUINE  "}.get(prefix, "")
    fig.suptitle(f"{tag}score={score:.4f} ({score*200:.1f}%)   {a}  vs  {b}", fontsize=9)
    fig.tight_layout()
    out = os.path.join(out_dir, f"{prefix}{score:.3f}_{os.path.splitext(a)[0]}__VS__{os.path.splitext(b)[0]}.png")
    fig.savefig(out, dpi=90)
    plt.close(fig)


def main(templ_dir):
    files = sorted(f for f in os.listdir(templ_dir) if f.endswith(".png"))
    if not files:
        print(f"No templates in {templ_dir}")
        return
    matcher = MiuraMatch(ch=MATCH_CH, cw=MATCH_CW, dilation=MATCH_DILATION,
                         ratio_argmax=MATCH_RATIO_ARGMAX,   # overlay must use the same
                         edge_inset=MATCH_EDGE_INSET)        # alignment the score did

    # per-guide output folder (e.g. inspect_pairs/G1), wiped and refilled each run
    guide = os.path.basename(os.path.normpath(templ_dir))
    out_dir = os.path.join(OUT_DIR, guide)
    if os.path.isdir(out_dir):
        for f in os.listdir(out_dir):
            if f.endswith(".png"):
                os.remove(os.path.join(out_dir, f))
    os.makedirs(out_dir, exist_ok=True)

    # Score every pair in parallel (templates loaded + pre-dilated once per worker).
    # t0/s0 are only needed for the handful of pairs we actually draw, so recompute
    # them on demand rather than in the O(n^2) loop.
    def offset(a, b):
        _, t0, s0 = matcher.score(model=load_templ(os.path.join(templ_dir, b)),
                                  probe=load_templ(os.path.join(templ_dir, a)))
        return int(t0), int(s0)

    flagged = 0
    impostors = []   # (score, a, b)
    best_genuine = None   # (score, a, b) — highest-scoring genuine pair
    for score, a, b in score_pairs_parallel(templ_dir, files):
        if identity(a) == identity(b):
            if best_genuine is None or score > best_genuine[0]:
                best_genuine = (score, a, b)
            if score <= THRESHOLD:
                t0, s0 = offset(a, b)
                save_pair_figure(templ_dir, out_dir, a, b, score, t0, s0)
                flagged += 1
                print(f"  LOW GENUINE     score={score:.4f}  {a}  vs  {b}")
        else:
            impostors.append((score, a, b))

    # best (highest-scoring) genuine pair — what a clean match looks like
    if best_genuine is not None:
        score, a, b = best_genuine
        t0, s0 = offset(a, b)
        save_pair_figure(templ_dir, out_dir, a, b, score, t0, s0, prefix="BEST_GENUINE_")
        print(f"  BEST GENUINE    score={score:.4f}  {a}  vs  {b}")

    # worst (highest-scoring) impostor pairs — the false-match danger
    impostors.sort(reverse=True)
    worst = impostors[:IMPOSTOR_TOP_N]
    for score, a, b in worst:
        t0, s0 = offset(a, b)
        save_pair_figure(templ_dir, out_dir, a, b, score, t0, s0, prefix="IMPOSTOR_")
        print(f"  WORST IMPOSTOR  score={score:.4f}  {a}  vs  {b}")

    best_n = 1 if best_genuine is not None else 0
    print(f"\n{flagged} low genuine + {best_n} best genuine + {len(worst)} worst impostor "
          f"figure(s) saved to {out_dir}/")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(sys.argv[1])                       # one explicit folder
    else:
        for g in GUIDES:                        # all guides
            d = os.path.join(TEMPL_ROOT, g)
            if os.path.isdir(d):
                print(f"\n===== {g} =====")
                main(d)
            else:
                print(f"[skip] {d} not found")
