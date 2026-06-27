import os
import time
import tkinter as tk
from tkinter import ttk
from tkinter.messagebox import showwarning
import cv2
import numpy as np
from PIL import Image, ImageTk, ImageOps
import threading
from picamera2 import Picamera2
from utils.led_control import adjust_leds_qp, turn_off_all, restore_leds
from utils.config import ROI_X0, ROI_Y0, ROI_X1, ROI_Y1, ROI_W, ROI_H

N_LIT_FRAMES = 8


def _capture_averaged(picam2, n=N_LIT_FRAMES):
    acc = picam2.capture_array().astype(np.float32)
    for _ in range(n - 1):
        acc += picam2.capture_array().astype(np.float32)
    return (acc / n).astype(np.uint8)


SESSION_NUMBER = 1

ROI_ASPECT = ROI_W / ROI_H

# Display sizes — keep ROI aspect ratio
LIVE_W = 455
LIVE_H = int(LIVE_W / ROI_ASPECT)   # 246

CAP_W  = 285
CAP_H  = int(CAP_W  / ROI_ASPECT)   # 154


class VideoFrame(ttk.Frame):

    def __init__(self, parent):
        s = ttk.Style()
        s.configure("Video.TFrame", background="black")
        super().__init__(parent, style="Video.TFrame")

        self.grid_columnconfigure(0, weight=6)
        self.grid_columnconfigure(1, weight=4)
        self.grid_rowconfigure(0, weight=9)
        self.grid_rowconfigure(1, weight=1)

        # --- Live preview (left, larger) ---
        self.panel = tk.Label(self, anchor="center", bg="#000000")
        self.panel.grid(column=0, row=0, sticky="nsew")

        # --- Last captured lit + SET AS TEMPLATE (right) ---
        right_frame = tk.Frame(self, bg="#1a1a1a")
        right_frame.grid(column=1, row=0, sticky="nsew")
        right_frame.grid_columnconfigure(0, weight=1)
        right_frame.grid_rowconfigure(0, weight=1)
        right_frame.grid_rowconfigure(1, weight=0)

        self._capture_panel = tk.Label(right_frame, bg="#222222", anchor="center",
                                       text="No capture yet", fg="#666666")
        self._capture_panel.grid(column=0, row=0, sticky="nsew")

        self.btn_set_tpl = tk.Button(right_frame, text="SET AS TEMPLATE",
                                     command=self._set_template_async)
        self.btn_set_tpl.grid(column=0, row=1, sticky="ew")

        # --- Button bar ---
        btn_frame = tk.Frame(self, bg="#000000")
        btn_frame.grid(column=0, row=1, columnspan=2, sticky="ew")
        btn_frame.grid_columnconfigure(0, weight=1)
        btn_frame.grid_columnconfigure(1, weight=1)

        self.btn_leds = tk.Button(btn_frame, text="ADJUST LEDS",
                                  command=self.adjust_leds_async)
        self.btn_leds.grid(column=0, row=0, sticky="ew")

        tk.Button(btn_frame, text="CAPTURE",
                  command=self.capture_img).grid(column=1, row=0, sticky="ew")

        # State
        self.video_frame = None   # raw numpy array, shared with CompareFrame
        self.img_ctr     = 0
        self._led_pwms   = None
        self._last_lit   = None   # full-res PIL, used for processing
        self._last_dark  = None
        self._tpl_veins  = None

        # Camera
        self.picam2 = Picamera2()
        config = self.picam2.create_still_configuration()
        self.picam2.configure(config)
        self.picam2.set_controls({"ExposureTime": 15000, "AeEnable": False, "AnalogueGain": 1.0})
        self.picam2.start()

        self.stopEvent = threading.Event()
        self.thread = threading.Thread(target=self.videoLoop, args=())
        self.thread.start()

    # -----------------------------------------------------------------------

    def capture_img(self):
        self.img_ctr += 1
        os.makedirs('data', exist_ok=True)
        base = f'data/capture_{self.img_ctr}'

        ref_mean = float(np.mean(self.picam2.capture_array()))

        turn_off_all()
        time.sleep(0.15)
        dark = self.picam2.capture_array()
        if not cv2.imwrite(f'{base}_dark.png', dark):
            raise Exception(f"Could not write {base}_dark.png")

        if self._led_pwms is not None:
            restore_leds(self._led_pwms)
        else:
            print("[WARN] LEDs not adjusted — lit frame may be unlit.")
        time.sleep(0.3)
        lit = _capture_averaged(self.picam2)
        turn_off_all()
        if not cv2.imwrite(f'{base}_lit.png', lit):
            raise Exception(f"Could not write {base}_lit.png")

        lit_mean = float(np.mean(lit))
        diff = abs(lit_mean - ref_mean)
        print(f"[CHECK] Pre-capture mean={ref_mean:.1f}  Lit-frame mean={lit_mean:.1f}  diff={diff:.1f}")
        if diff > 20:
            print(f"[WARN]  Brightness mismatch ({diff:.1f} > 20) — LEDs may not have restored correctly")

        self._last_lit  = Image.fromarray(lit)
        self._last_dark = Image.fromarray(dark)

        # Show cropped + mirrored lit in capture panel
        cap_img   = self._crop_roi(self._last_lit).resize((CAP_W, CAP_H), Image.LANCZOS)
        cap_img   = ImageOps.mirror(cap_img)
        cap_photo = ImageTk.PhotoImage(cap_img)
        self._capture_panel.configure(image=cap_photo, text="", bg="#000000")
        self._capture_panel.image = cap_photo

        print(f"Saved {base}_dark.png and {base}_lit.png")

    def _set_template_async(self):
        if self._last_lit is None:
            showwarning("No capture", "Capture an image first")
            return
        self.btn_set_tpl.config(state="disabled", text="PROCESSING...")
        threading.Thread(target=self._set_template, daemon=True).start()

    def _set_template(self):
        try:
            save_dir = f"debug/template_{time.strftime('%Y%m%d_%H%M%S')}"
            self._tpl_veins = self._compute_veins(self._last_lit, self._last_dark,
                                                   save_dir=save_dir)
            print("[VideoFrame] Template set")
        except Exception as e:
            print(f"[VideoFrame] Template error: {e}")
        finally:
            self.btn_set_tpl.config(state="normal", text="SET AS TEMPLATE")

    def _compute_veins(self, lit_pil, dark_pil, save_dir=None):
        from data_processing.preprocessing import preprocess, generate_template, Device
        import matplotlib.pyplot as plt

        if save_dir is not None:
            os.makedirs(save_dir, exist_ok=True)
            lit_pil.save(os.path.join(save_dir, "00_lit_raw.png"))
            if dark_pil is not None:
                dark_pil.save(os.path.join(save_dir, "00_dark_raw.png"))

        lit_pre  = preprocess(lit_pil,  Device.UTSID, test_dir=save_dir)
        dark_pre = preprocess(dark_pil, Device.UTSID) if dark_pil is not None else None
        veins    = generate_template(lit_pre, dark_img=dark_pre, test_dir=save_dir)

        if save_dir is not None:
            plt.imsave(os.path.join(save_dir, "09_binary_template.png"), veins, cmap="grey")
            print(f"[DEBUG] Saved pipeline stages to {save_dir}/")

        return (veins > 0).astype(np.float64)

    def adjust_leds_async(self):
        self.btn_leds.config(state="disabled", text="ADJUSTING...")
        def _run():
            self._led_pwms = adjust_leds_qp(self.picam2.capture_array)
            turn_off_all()
            self.btn_leds.config(state="normal", text="ADJUST LEDS")
        threading.Thread(target=_run, daemon=True).start()

    # -----------------------------------------------------------------------

    @staticmethod
    def _crop_roi(pil_img):
        """Crop a PIL image to the finger ROI."""
        return pil_img.crop((ROI_X0, ROI_Y0, ROI_X1, ROI_Y1))

    def videoLoop(self):
        try:
            while not self.stopEvent.is_set():
                self.video_frame = self.picam2.capture_array()
                # Crop to finger ROI for display
                cropped = self.video_frame[ROI_Y0:ROI_Y1, ROI_X0:ROI_X1]
                image = Image.fromarray(cropped).resize((LIVE_W, LIVE_H))
                image = ImageOps.mirror(image)
                image = ImageTk.PhotoImage(image)
                self.panel.configure(image=image)
                self.panel.image = image
        except RuntimeError as e:
            print(f"[INFO] caught a RuntimeError: {e}")
