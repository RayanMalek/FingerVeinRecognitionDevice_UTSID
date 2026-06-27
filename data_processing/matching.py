import os
import h5py
import itertools
import datetime
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import scipy.ndimage
import matplotlib
import matplotlib.pyplot as plt
from PIL import Image
from Miura.MiuraMatch import MiuraMatch
from utils.config import (MATCH_CH, MATCH_CW, MATCH_DILATION, MATCH_RATIO_ARGMAX,
                          MATCH_EDGE_INSET)

TEMPL_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Templates/UTSID"
CH = MATCH_CH
CW = MATCH_CW
DIL = MATCH_DILATION
RATIO = MATCH_RATIO_ARGMAX
INSET = MATCH_EDGE_INSET


def load_binary(path):
    arr = np.array(Image.open(path).convert('L'))
    return (arr > 127).astype(np.float64)


def identity(filename):
    return tuple(os.path.splitext(filename)[0].split("_")[:3])


# ── Parallel pair scoring ─────────────────────────────────────────────────────
# The O(n^2) matching loop is the bottleneck. Two wins, both applied here:
#   1. Load each template (and pre-dilate it, if MATCH_DILATION>0) ONCE per worker
#      instead of re-reading/re-dilating it for every pair it appears in.
#   2. Spread the independent pair scores across CPU cores with a process pool.
# Pre-dilating + a dilation=0 matcher is bit-identical to in-matcher dilation.
_POOL = {}


def _dilate_bin(b, r):
    if r <= 0:
        return b
    fp = np.ones((2 * r + 1, 2 * r + 1), dtype=bool)
    return scipy.ndimage.binary_dilation(b > 0, structure=fp).astype(np.float64)


def _inset_bin(b, frac):
    """Zero the top/bottom `frac` of the template's finger height (edge rails).
    Mirrors MiuraMatch._inset; applied before pre-dilation so the cohort path matches
    the in-matcher behaviour."""
    if frac <= 0:
        return b
    rows = np.where((b > 0).any(1))[0]
    if rows.size == 0:
        return b
    top, bot = int(rows.min()), int(rows.max())
    m = int(round((bot - top) * frac))
    out = b.copy(); out[:top + m] = 0; out[bot - m + 1:] = 0
    return out


def _pool_init(directory, files, ch, cw, dilation, ratio_argmax=False, inset=0.0):
    # inset edge rails THEN pre-dilate, once per template (matcher then runs inset-free)
    _POOL["T"] = {f: _dilate_bin(_inset_bin(load_binary(os.path.join(directory, f)), inset), dilation)
                  for f in files}
    _POOL["m"] = MiuraMatch(ch=ch, cw=cw, dilation=0,   # templates pre-inset + pre-dilated
                            ratio_argmax=ratio_argmax)


def _score_chunk(pairs):
    T, m = _POOL["T"], _POOL["m"]
    out = []
    for a, b in pairs:
        ta, tb = T[a], T[b]
        if ta.shape == tb.shape:
            out.append((float(m.score(model=tb, probe=ta)[0]), a, b))
    return out


def score_pairs_parallel(directory, files=None, workers=None):
    """Score every template pair in `directory` -> [(score, a, b), ...]."""
    if files is None:
        files = sorted(f for f in os.listdir(directory) if f.endswith(".png"))
    pairs = list(itertools.combinations(files, 2))
    if not pairs:
        return []
    if workers is None:
        workers = min(os.cpu_count() or 1, 10)
    # Small jobs: run serially — pool startup isn't worth it.
    if workers <= 1 or len(pairs) < 300:
        _pool_init(directory, files, CH, CW, DIL, RATIO, INSET)
        try:
            return _score_chunk(pairs)
        finally:
            _POOL.clear()
    chunksize = max(1, len(pairs) // (workers * 4))
    chunks = [pairs[i:i + chunksize] for i in range(0, len(pairs), chunksize)]
    results = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_pool_init,
                             initargs=(directory, files, CH, CW, DIL, RATIO, INSET)) as ex:
        for r in ex.map(_score_chunk, chunks):
            results.extend(r)
    return results


def compare_whole_dataset(directory):
    files = sorted([f for f in os.listdir(directory) if f.endswith(".png")])
    print(f"[INFO] {len(files)} templates in {directory}")
    total = len(files) * (len(files) - 1) // 2
    print(f"[INFO] Scoring {total} pairs (parallel)...")
    genuine = []
    impostor = []
    genuine_pairs  = []   # (score, a, b) for every genuine pair
    impostor_pairs = []   # (score, a, b) for every impostor pair
    for score, a, b in score_pairs_parallel(directory, files):
        if identity(a) == identity(b):
            genuine.append(score)
            genuine_pairs.append((score, a, b))
        else:
            impostor.append(score)
            impostor_pairs.append((score, a, b))
    print(f"\n[INFO] genuine={len(genuine)}  impostor={len(impostor)}")
    if genuine:
        print(f"  Genuine  mean={np.mean(genuine):.4f}  std={np.std(genuine):.4f}")
    if impostor:
        print(f"  Impostor mean={np.mean(impostor):.4f}  std={np.std(impostor):.4f}")

    # Flag problem pairs: genuine pairs that score worse than the best impostor
    # (i.e. they overlap the impostor distribution → likely a bad capture/template).
    if genuine and impostor:
        thr = max(impostor)
        bad = sorted([p for p in genuine_pairs if p[0] <= thr])
        print(f"\n  [FLAG] genuine pairs at/below worst impostor ({thr:.4f}): {len(bad)}")
        for score, a, b in bad:
            print(f"    LOW GENUINE  score={score:.4f}  {a}  vs  {b}")
        # also surface the overall weakest genuine pairs even if above threshold
        weakest = sorted(genuine_pairs)[:3]
        print(f"  [INFO] weakest genuine pairs:")
        for score, a, b in weakest:
            print(f"    score={score:.4f}  {a}  vs  {b}")
        # tally which single file appears most in the bad pairs → the likely culprit
        if bad:
            from collections import Counter
            tally = Counter()
            for _, a, b in bad:
                tally[a] += 1
                tally[b] += 1
            print(f"  [INFO] files most often in low pairs (likely bad captures):")
            for fname, cnt in tally.most_common(3):
                print(f"    {cnt}x  {fname}")

    os.makedirs("data_processing", exist_ok=True)
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    with h5py.File("data_processing/data.hdf5", "w") as f:
        f.create_dataset(f"{stamp}_genuine", data=genuine)
        f.create_dataset(f"{stamp}_impostor", data=impostor)
    return genuine, impostor, genuine_pairs, impostor_pairs


def plot_histogram(genuine, impostor):
    plt.figure()
    plt.hist(genuine,  range=[0.0, 0.5], density=True, bins=40, alpha=0.6, color='blue', label='Genuine')
    plt.hist(impostor, range=[0.0, 0.5], density=True, bins=40, alpha=0.6, color='red',  label='Impostor')
    plt.title('Score distribution')
    plt.xlabel('Match score (x200 = %)')
    plt.ylabel('Normalised frequency')
    plt.legend(loc='upper right')
    plt.tight_layout()
    plt.show()


def compute_det(genuine, impostor):
    thresholds = np.arange(0.0, 0.505, 0.001)
    fmr  = np.array([np.mean([s >= th for s in impostor]) * 100 for th in thresholds])
    fnmr = np.array([np.mean([s <  th for s in genuine])  * 100 for th in thresholds])
    return fmr, fnmr, thresholds


def plot_det(fmr, fnmr):
    fig, ax = plt.subplots()
    ax.plot(fmr, fnmr)
    ticks = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50]
    ax.set_xscale('log')
    ax.set_yscale('log')
    ax.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.get_yaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.set_xticks(ticks)
    ax.set_yticks(ticks)
    ax.set_xlim(0.1, 50)
    ax.set_ylim(0.1, 50)
    ax.set_xlabel('False Match Rate (%)')
    ax.set_ylabel('False Non-Match Rate (%)')
    ax.set_title('DET Curve')
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    genuine, impostor, _, _ = compare_whole_dataset(TEMPL_DIRECTORY)
    plot_histogram(genuine, impostor)
    fmr, fnmr, _ = compute_det(genuine, impostor)
    plot_det(fmr, fnmr)
    eer_idx = np.argmin(np.abs(fmr - fnmr))
    print(f"\nEER ~= {(fmr[eer_idx] + fnmr[eer_idx]) / 2:.2f}%  at threshold {eer_idx / 1000:.3f}")
