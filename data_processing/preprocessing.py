from PIL import Image, ImageOps
import os
import matplotlib.pyplot as plt
import numpy as np
import cv2
import math
from enum import Enum
from Miura.MaximumCurvature import MaximumCurvature
from data_processing.lee_region import lee_region
from data_processing.huang_normalise import huang_normalise
from utils.config import ROI_X0, ROI_Y0, ROI_X1, ROI_Y1, PREPROCESS_SCALE

class Device(Enum):
    UTSID = 1
    UTFVD = 2

DEVICE = Device.UTSID
GUIDE = DEVICE.name
DATA_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Data"
PREPROCESS_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Preprocess"
ROI_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/ROI"
NORMALIZE_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Normalize"
TEMPL_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Templates"
TEST_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Test"

# Single-image test mode: when True, run the pipeline on TEST_FILENAME only
# and write every intermediate stage to TEST_DIRECTORY.
TEST_MODE = True
TEST_LIT_FILENAME  = "mohamed_RH-middle_G3_S1_C1_lit.png"
TEST_DARK_FILENAME = "mohamed_RH-middle_G3_S1_C1_dark.png"  # set to None to skip dark-frame ROI

# Compare mode: when True, run the pipeline on TWO lit files (in FULL_DATA_DIRECTORY)
# and dump each one's intermediate stages into its own subfolder of TEST_DIRECTORY,
# so you can compare them stage by stage. Dark frame auto-paired by filename.
COMPARE_MODE  = False
COMPARE_LIT_A = "antek_RH-middle_G3_S1_C1_lit.png"
COMPARE_LIT_B = "antek_RH-middle_G3_S2_C1_lit.png"

# Dark-frame LED hot-spot removal before ROI detection.
# LED holes leak saturated dots (~255) into the dark frame that fool lee_region.
# Only pixels brighter than this are replaced by their local median; everything
# else is untouched. MUST sit ABOVE the daylight background: a bright-ambient dark
# frame can have background ~110, so the old value 60 wrongly treated ~30% of the
# frame (the whole background) as hot-spots and flattened the finger-edge contrast,
# shrinking the detected ROI by ~18px and breaking matching. 200 clears any ambient
# background while still catching saturated (~255) dots. Set to None to disable.
DARK_HOTSPOT_CLIP = 145

# Night captures have no daylight backlight, so the dark frame is ~black (mean ~1)
# and yields no finger silhouette for the ROI. When the dark frame's mean is below
# this, fall back to extracting the ROI from the lit frame instead. Day dark frames
# run ~35-60, night ~1, so 15 cleanly separates them.
DARK_ROI_MIN_MEAN = 15

# Image scale fed to MaximumCurvature. kappa = g2/(1+g1^2)^1.5 is scale-dependent: at
# [0,255] the large gradients at the finger EDGES inflate the denominator and damp those
# high-gradient rails, leaving the smoother interior veins; at [0,1] kappa ~= g2 so the
# non-discriminative edge rails are detected too (and then need edge_inset to remove).
# Feeding [0,255] suppresses the rails at extraction. 255.0 = uint8 regime; 1.0 = float
# [0,1] (im2double / MATLAB) regime. Cohort EER (ratio-argmax, dilation 2, no edge_inset):
# 1.40% at 255.0 vs 1.39% at 1.0; with edge_inset 0.20 the [0,1] regime reaches 0.76%.
CURVATURE_INPUT_SCALE = 255.0

# Adaptive histogram equalisation (CLAHE) on the normalised finger image before vein
# extraction, to boost local vein contrast. Applied BEFORE the [0,255] scaling above.
# Tested and found to HURT (cohort EER ~5% vs ~1.4%) — it amplifies noise into spurious
# veins that inflate impostor overlap. Kept as a toggle for comparison. False = skip.
AHE_ENABLE     = False  
AHE_CLIP_LIMIT = 2.0
AHE_TILE_GRID  = (8, 8)

# Per-image progress prints. Batch callers (e.g. sweep_targets) set this False to
# keep the log readable when generating hundreds of templates.
VERBOSE = True

# Optional: skip lee_region and load a pre-computed region from disk.
# Set to None to use lee_region as normal.
EXTERNAL_REGION_PATH = None

# Optional: skip huang_normalise and load pre-computed normalized image+region.
# Both paths must be set together, or both None.
EXTERNAL_NORMALIZE_PATH = None
EXTERNAL_NORMALIZE_REGION_PATH = None

# Override data folder. Set to None to use DATA_DIRECTORY/GUIDE/DATA_VERSION.
CUSTOM_DATA_DIRECTORY = "/Users/rayanmalek/Documents/THESIS/Data/UTSID/G3"

DATA_VERSION = "V1" if DEVICE == Device.UTSID else ""
if CUSTOM_DATA_DIRECTORY is not None:
    FULL_DATA_DIRECTORY = CUSTOM_DATA_DIRECTORY
elif DATA_VERSION:
    FULL_DATA_DIRECTORY = os.path.join(DATA_DIRECTORY, GUIDE, DATA_VERSION)
else:
    FULL_DATA_DIRECTORY = os.path.join(DATA_DIRECTORY, GUIDE)
FULL_PREPROCESS_DIRECTORY       = os.path.join(PREPROCESS_DIRECTORY, GUIDE)
FULL_ROI_DIRECTORY       = os.path.join(ROI_DIRECTORY, GUIDE)
FULL_NORMALIZE_DIRECTORY = os.path.join(NORMALIZE_DIRECTORY, GUIDE)
FULL_TEMPL_DIRECTORY     = os.path.join(TEMPL_DIRECTORY, GUIDE)

if __name__ == "__main__":
    for _d in (FULL_PREPROCESS_DIRECTORY, FULL_ROI_DIRECTORY, FULL_NORMALIZE_DIRECTORY, FULL_TEMPL_DIRECTORY, TEST_DIRECTORY):
        os.makedirs(_d, exist_ok=True)


def _clear_directory(path):
    if not os.path.isdir(path):
        return
    for entry in os.listdir(path):
        full = os.path.join(path, entry)
        if os.path.isfile(full) or os.path.islink(full):
            os.remove(full)


# sigma is the vein-width scale in pixels (5 at full res). Scale it with the
# downscale factor so the detector matches the now-smaller veins.
max_curvature = MaximumCurvature(sigma=5 * PREPROCESS_SCALE)


def preprocess(img, device: Device, test_dir=None):

    def _save(stage_name, obj):
        if test_dir is None:
            return
        path = os.path.join(test_dir, f"{stage_name}.png")
        if isinstance(obj, Image.Image):
            obj.save(path)
        else:
            plt.imsave(path, obj, cmap="grey")

    _save("01_original", img)

    if device == Device.UTSID:
        left, top, right, bottom = ROI_X0, ROI_Y0, ROI_X1, ROI_Y1
    else:
        left, top, right, bottom = 0, 0, 648, 340
    img = img.crop((left, top, right, bottom))
    _save("02_crop", img)

    img = np.array(img)
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    _save("05_grayscale", img)

    if PREPROCESS_SCALE != 1.0:
        h, w = img.shape
        img = cv2.resize(img, (int(round(w * PREPROCESS_SCALE)),
                               int(round(h * PREPROCESS_SCALE))),
                         interpolation=cv2.INTER_AREA)
        _save("05b_downscaled", img)

    return Image.fromarray(img)


def batch_preprocess(src_directory):
    _clear_directory(FULL_PREPROCESS_DIRECTORY)
    for file in os.listdir(src_directory):
        filename = os.fsdecode(file)
        img = Image.open(os.path.join(FULL_DATA_DIRECTORY, filename), mode="r")
        result = preprocess(img, DEVICE)
        plt.imsave(os.path.join(FULL_PREPROCESS_DIRECTORY, filename), result, cmap="grey")
    print("[INFO] Batch preprocessing completed")


def _load_external_region(path, target_shape):
    region_img = np.array(Image.open(path).convert('L'))
    if region_img.shape != target_shape:
        region_img = cv2.resize(region_img, (target_shape[1], target_shape[0]),
                                interpolation=cv2.INTER_NEAREST)
    region_bool = region_img > 127
    region = region_bool.astype(np.float64) * 255

    h, w = region_bool.shape
    edges = np.zeros((2, w), dtype=np.float64)
    for x in range(w):
        col = np.where(region_bool[:, x])[0]
        if col.size > 0:
            edges[0, x] = col[0]
            edges[1, x] = col[-1]
        else:
            edges[0, x] = 0
            edges[1, x] = h - 1
    return region, edges




def generate_template(lit_img, dark_img=None, filename=None, test_dir=None):
    """
    lit_img  — PIL image with LEDs on (used for normalisation and Miura).
    dark_img — optional PIL image with LEDs off (used for ROI extraction only).
               When provided the finger boundary is detected on the clean
               silhouette instead of the vein-textured lit image.
    """
    lit_img = ImageOps.grayscale(lit_img)
    im_arr  = np.array(lit_img)

    # ROI — use dark frame if available, otherwise use lit frame
    dark_arr = None
    if EXTERNAL_REGION_PATH is not None:
        region, edges = _load_external_region(EXTERNAL_REGION_PATH, im_arr.shape)
        print(f"[INFO] Using external region from {EXTERNAL_REGION_PATH}")
    elif dark_img is not None and np.array(ImageOps.grayscale(dark_img)).mean() < DARK_ROI_MIN_MEAN:
        # Night capture: no daylight backlight, so the dark frame is ~black and
        # carries no finger silhouette (day dark mean ~35-60, night ~1). Extract the
        # ROI from the LIT frame instead, where the transilluminated finger is bright
        # on a dark background -> invert_mask=False (the opposite of the dark frame).
        region, edges = lee_region(im_arr, 20, 40, border_type=cv2.BORDER_REFLECT_101,
                                   invert_mask=False)
        if VERBOSE:
            mean = np.array(ImageOps.grayscale(dark_img)).mean()
            print(f"[INFO] Dark frame near-black (mean={mean:.0f}<{DARK_ROI_MIN_MEAN}); "
                  f"ROI extracted from LIT frame")
    elif dark_img is not None:
        dark_arr = np.array(ImageOps.grayscale(dark_img))
        if DARK_HOTSPOT_CLIP is not None:
            hot = dark_arr > DARK_HOTSPOT_CLIP
            if hot.any():
                # Replace bright artefacts (LED dots AND larger glints/streaks) with
                # the actual background level, estimated from the top/bottom margin
                # strips' non-hot pixels. A local median fails on large bright
                # regions; a flat background fill works regardless of artefact size.
                h = dark_arr.shape[0]
                m = max(1, int(h * 0.15))
                margins = np.concatenate([dark_arr[:m].ravel(), dark_arr[-m:].ravel()])
                clean = margins[margins <= DARK_HOTSPOT_CLIP]
                bg_est = float(np.median(clean)) if clean.size else float(np.median(dark_arr[~hot]))
                dark_arr = dark_arr.copy()
                dark_arr[hot] = bg_est
                dark_arr = dark_arr.astype(np.uint8)
                if VERBOSE:
                    print(f"[INFO] Filled {int(hot.sum())} bright-artefact pixels with bg={bg_est:.0f}")
        region, edges = lee_region(dark_arr, 20, 40, border_type=cv2.BORDER_REPLICATE,
                                   invert_mask=True)
        if VERBOSE:
            print("[INFO] ROI extracted from dark frame")
    else:
        region, edges = lee_region(im_arr, 4, 40, border_type=cv2.BORDER_REPLICATE,
                                   invert_mask=(DEVICE == Device.UTSID))

    region_bool = region.astype(bool)
    mask_img = region_bool.astype(np.uint8) * 255
    masked   = im_arr.copy()
    masked[~region_bool] = 0

    if test_dir is not None:
        plt.imsave(os.path.join(test_dir, "06_roi_mask.png"), mask_img, cmap="grey")
        plt.imsave(os.path.join(test_dir, "07_roi_masked.png"), masked, cmap="grey")
        h, w = im_arr.shape
        edge_rgb = np.stack([im_arr, im_arr, im_arr], axis=-1).astype(np.uint8)
        for x in range(w):
            yu = int(round(edges[0, x]))
            yl = int(round(edges[1, x]))
            if 0 <= yu < h:
                edge_rgb[yu, x] = [255, 0, 0]
            if 0 <= yl < h:
                edge_rgb[yl, x] = [255, 0, 0]
        plt.imsave(os.path.join(test_dir, "06b_edges_overlay.png"), edge_rgb)

        # Same edges drawn on the dark frame (what the ROI was actually computed from)
        if dark_arr is not None:
            dark_rgb = np.stack([dark_arr, dark_arr, dark_arr], axis=-1).astype(np.uint8)
            for x in range(w):
                yu = int(round(edges[0, x]))
                yl = int(round(edges[1, x]))
                if 0 <= yu < h:
                    dark_rgb[yu, x] = [255, 0, 0]
                if 0 <= yl < h:
                    dark_rgb[yl, x] = [255, 0, 0]
            plt.imsave(os.path.join(test_dir, "06c_edges_overlay_dark.png"), dark_rgb)
    elif filename is not None:
        plt.imsave(os.path.join(FULL_ROI_DIRECTORY, "mask_" + filename), mask_img, cmap="grey")
        plt.imsave(os.path.join(FULL_ROI_DIRECTORY, filename), masked, cmap="grey")

    # Huang normalise
    if EXTERNAL_NORMALIZE_PATH is not None and EXTERNAL_NORMALIZE_REGION_PATH is not None:
        im_arr = np.array(Image.open(EXTERNAL_NORMALIZE_PATH).convert('L'))
        region, _ = _load_external_region(EXTERNAL_NORMALIZE_REGION_PATH, im_arr.shape)
        print("[INFO] Using external normalized image+region (skipping huang_normalise)")
    else:
        im_arr = im_arr.astype(np.float64) / 255.0
        im_arr, region, _, _ = huang_normalise(im_arr, region, edges, fitter='robustfit')

    if test_dir is not None:
        plt.imsave(os.path.join(test_dir, "08_normalize.png"), im_arr, cmap="grey")
        plt.imsave(os.path.join(test_dir, "08b_normalize_region.png"), region, cmap="grey")
    elif filename is not None:
        plt.imsave(os.path.join(FULL_NORMALIZE_DIRECTORY, filename), im_arr, cmap="grey")

    finger_image = im_arr
    # Adaptive histogram equalisation (CLAHE) before vein extraction (toggle).
    if AHE_ENABLE:
        u8 = np.clip(finger_image * 255.0, 0, 255).astype(np.uint8)
        clahe = cv2.createCLAHE(clipLimit=AHE_CLIP_LIMIT, tileGridSize=AHE_TILE_GRID)
        finger_image = clahe.apply(u8).astype(np.float64) / 255.0
        if test_dir is not None:
            plt.imsave(os.path.join(test_dir, "08d_ahe.png"), finger_image, cmap="grey")
    # Scale to the [0,255] curvature regime (see CURVATURE_INPUT_SCALE) so the
    # high-gradient finger-edge rails are damped at extraction. Display/saves above stay
    # in [0,1]; only the vein extractor sees the rescaled image.
    curv_input = finger_image * CURVATURE_INPUT_SCALE

    if test_dir is not None:
        kappa    = max_curvature.detect_valleys(curv_input, region)
        V        = max_curvature.eval_vein_probabilities(kappa)
        Cd       = max_curvature.connect_centres(V)
        veins_raw = np.amax(Cd, axis=2)
        plt.imsave(os.path.join(test_dir, "08c_curvature_raw.png"), veins_raw, cmap="grey")
        templ = max_curvature.binarise(veins_raw)
        templ_float = (templ > 0).astype(np.float64)
        overlay = np.zeros((im_arr.shape[0], im_arr.shape[1], 3))
        overlay[:, :, 0] = finger_image
        overlay[:, :, 1] = np.clip(finger_image + 0.2 * templ_float, 0, 1)
        overlay[:, :, 2] = finger_image
        plt.imsave(os.path.join(test_dir, "10_overlay.png"), overlay)
    else:
        templ = max_curvature(curv_input, region)

    if VERBOSE:
        print("[INFO] Template Generated")
    return templ


def batch_templates(src_directory):
    """Process all lit images in src_directory, pairing each with its _dark counterpart."""
    _clear_directory(FULL_ROI_DIRECTORY)
    _clear_directory(FULL_NORMALIZE_DIRECTORY)
    _clear_directory(FULL_TEMPL_DIRECTORY)
    for file in os.listdir(src_directory):
        filename = os.fsdecode(file)
        if not filename.endswith("_lit.png"):
            continue
        dark_filename = filename.replace("_lit.png", "_dark.png")
        dark_path = os.path.join(src_directory, dark_filename)

        lit_img  = Image.open(os.path.join(src_directory, filename), mode="r")
        dark_img = Image.open(dark_path, mode="r") if os.path.exists(dark_path) else None
        if dark_img is None:
            print(f"[WARN] No dark frame for {filename}, using lit for ROI")

        lit_pre  = preprocess(lit_img, DEVICE)
        dark_pre = preprocess(dark_img, DEVICE) if dark_img is not None else None

        result = generate_template(lit_pre, dark_img=dark_pre, filename=filename)
        plt.imsave(os.path.join(FULL_TEMPL_DIRECTORY, filename), result, cmap="grey")
    print("[INFO] Batch template generation completed")


def test_pipeline(lit_filename, dark_filename=None, out_dir=TEST_DIRECTORY):
    _clear_directory(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    lit_img  = Image.open(os.path.join(FULL_DATA_DIRECTORY, lit_filename), mode="r")
    lit_pre  = preprocess(lit_img, DEVICE, test_dir=out_dir)

    dark_pre = None
    if dark_filename is not None:
        dark_path = os.path.join(FULL_DATA_DIRECTORY, dark_filename)
        if os.path.exists(dark_path):
            dark_img = Image.open(dark_path, mode="r")
            dark_pre = preprocess(dark_img, DEVICE)
        else:
            print(f"[WARN] Dark file not found: {dark_path}")

    templ = generate_template(lit_pre, dark_img=dark_pre, test_dir=out_dir)
    plt.imsave(os.path.join(out_dir, "09_template.png"), templ, cmap="grey")
    print(f"[INFO] Pipeline stages for {lit_filename} -> {out_dir}/")
    return templ


def compare_pipeline(lit_a, lit_b):
    """Run the full pipeline on two *_lit.png files (in FULL_DATA_DIRECTORY) and
    dump every intermediate stage into its OWN subfolder of TEST_DIRECTORY, so the
    two can be compared stage by stage. Dark frame auto-paired by name."""
    for f in (lit_a, lit_b):
        dark = f.replace("_lit.png", "_dark.png")
        out  = os.path.join(TEST_DIRECTORY, os.path.splitext(f)[0])
        test_pipeline(f, dark, out_dir=out)


if __name__ == "__main__":
    if COMPARE_MODE:
        compare_pipeline(COMPARE_LIT_A, COMPARE_LIT_B)
    elif TEST_MODE:
        test_pipeline(TEST_LIT_FILENAME, TEST_DARK_FILENAME)
    else:
        batch_preprocess(FULL_DATA_DIRECTORY)
        batch_templates(FULL_PREPROCESS_DIRECTORY)
