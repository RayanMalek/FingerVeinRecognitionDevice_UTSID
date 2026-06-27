%% run_pipeline.m
% Standalone single-image version of demo.m's Match-button pipeline.
% Loads one image, runs lee_region -> huang_normalise -> miura_max_curvature
% -> binarize, and saves every intermediate as a PNG inside ./test/.
%
% Usage: edit INPUT_PATH below, then press F5 (or type `run_pipeline`).

INPUT_PATH = '/Users/rayanmalek/Documents/THESIS/Data/UTSID/RAYAN_L_Middle_1_4.png';   % <-- set this to your image
OUTPUT_DIR = 'test';
DEVICE     = 'UTSID';   % 'UTSID' or 'UTFVD' — controls per-device crop+rotation
                        % to mirror preprocessing.py.

if ~exist(OUTPUT_DIR, 'dir')
    mkdir(OUTPUT_DIR);
end

%% Stage 0: load image as grayscale double in [0,1]
raw = imread(INPUT_PATH);
if size(raw, 3) == 3
    raw = rgb2gray(raw);
end
img = im2double(raw);

%% Stage 0b: device-specific framing (mirrors preprocessing.py's preprocess())
% Python coords are (left, top, right, bottom) with right/bottom exclusive
% and 0-indexed. MATLAB indexes 1-based and inclusive on both ends, so each
% coord shifts by +1 except `right`/`bottom` which stay (since exclusive→inclusive
% on a 1-based axis cancels the offset).
switch DEVICE
    case 'UTSID'
        % Crop UTSID finger region from raw 1280×800 sensor frame
        % Python: img.crop((420, 50, 700, 520)) → height=470, width=280
        img = img(51:520, 421:700);
        % Rotate 90° counter-clockwise so finger lies horizontal — matches
        % np.rot90(arr) in preprocess(). After rot90 → height=280, width=470.
        img = rot90(img);
        % UTSID captures use reflective illumination (bright background, dark
        % finger silhouette). Invert so the rest of the pipeline sees the
        % canonical "bright finger on dark background" Lee/Miura expect.
        img = 1 - img;
    case 'UTFVD'
        % UTFVD frames are already at the device's hardware ROI (648×340).
        % Crop is a no-op if the input is already at this size; if larger
        % (e.g., raw 1280×800 capture), this trims to the upper-left 648×340.
        if size(img, 1) >= 340 && size(img, 2) >= 648
            img = img(1:340, 1:648);
        end
    otherwise
        error('run_pipeline:UnknownDevice', ...
            'DEVICE must be ''UTSID'' or ''UTFVD'', got ''%s''', DEVICE);
end

imwrite(img, fullfile(OUTPUT_DIR, '01_input.png'));

%% Stage 1: lee_region (finger region + upper/lower edges)
[region, edges] = lee_region(img, 4, 40);
imwrite(region, fullfile(OUTPUT_DIR, '02a_region.png'));

[h, w] = size(img);
edge_rgb = repmat(img, [1 1 3]);
red = zeros(h, w);
for x = 1:w
    yu = round(edges(1, x));
    yl = round(edges(2, x));
    if yu >= 1 && yu <= h, red(yu, x) = 1; end
    if yl >= 1 && yl <= h, red(yl, x) = 1; end
end
edge_rgb(:,:,1) = max(edge_rgb(:,:,1), red);
edge_rgb(:,:,2) = edge_rgb(:,:,2) .* (1 - red);
edge_rgb(:,:,3) = edge_rgb(:,:,3) .* (1 - red);
imwrite(edge_rgb, fullfile(OUTPUT_DIR, '02b_edges_overlay.png'));

%% Stage 2: huang_normalise (rotate/translate finger to canonical pose)
[norm_img, norm_region] = huang_normalise(img, region, edges);
imwrite(norm_img,    fullfile(OUTPUT_DIR, '03a_normalised.png'));
imwrite(norm_region, fullfile(OUTPUT_DIR, '03b_normalised_region.png'));

%% Stage 3: miura_max_curvature (vein-score image)
sigma = 5;
veins_raw = miura_max_curvature(norm_img, norm_region, sigma);
imwrite(mat2gray(veins_raw), fullfile(OUTPUT_DIR, '04_curvature.png'));

%% Stage 4: binarize (final binary vein mask) -- raw curvature, NOT rescaled
veins_bin = binarize(veins_raw, 'median');
imwrite(veins_bin, fullfile(OUTPUT_DIR, '05_binary_veins.png'));

%% Stage 5: overlay view (matches demo.m's cap_disp_mode "Overlay")
overlay = zeros([size(norm_img) 3]);
overlay(:,:,1) = norm_img;
overlay(:,:,2) = norm_img + 0.2 * double(veins_bin);
overlay(:,:,3) = norm_img;
overlay = min(max(overlay, 0), 1);
imwrite(overlay, fullfile(OUTPUT_DIR, '06_overlay.png'));

fprintf('Pipeline complete. Outputs written to %s/\n', OUTPUT_DIR);
