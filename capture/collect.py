"""
Experiment data-collection app.
Run from the UTFVD-E directory:
    python3 collect.py

Captures dark + lit frame pairs into a per-guide folder, named with the full
experiment label:

    data/G<guide>/<name>_<L|R>H-<finger>_G<guide>_S<session>_C<capture>_lit.png
                                                                          _dark.png

    e.g. data/G2/p1_LH-index_G2_S1_C1_lit.png

Set Participant / Guide / Session / Hand / Finger / Capture in the UI, then CAPTURE.
The filename is fully determined by the selectors, so re-capturing the same
selection overwrites it (use this to re-shoot a misfire).

Controls:
  G1 / G2 / G3 — apply that guide's LED PWM preset (GUIDE_PRESETS)
  LED CTRL     — manual per-pair PWM sliders (PRINT VALUES prints brightness)
  CAPTURE      — take a dark+lit pair and save
"""

# allow running from any cwd: put the repo root on sys.path
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import os
import time
import tkinter as tk
from tkinter import ttk
import cv2
import numpy as np
from PIL import Image, ImageTk, ImageOps
import threading
from picamera2 import Picamera2
from utils.led_control import (turn_off_all, restore_leds,
                               _set_pair, NUM_PAIRS, PWM_MAX, band_report)
from utils.config import ROI_X0, ROI_Y0, ROI_X1, ROI_Y1, ROI_W, ROI_H

N_LIT_FRAMES = 8


def _capture_averaged(picam2, n=N_LIT_FRAMES):
    acc = picam2.capture_array().astype(np.float32)
    for _ in range(n - 1):
        acc += picam2.capture_array().astype(np.float32)
    return (acc / n).astype(np.uint8)

LIVE_W = 560
LIVE_H = int(LIVE_W * ROI_H / ROI_W)   # keep aspect ratio

# Per-guide LED PWM presets — the "G1/G2/G3" buttons apply these directly (pair 0 = 0).
# Tuned from the lighting-sweep experiment (analyze_lighting.py): each guide's old
# hand-tuned preset scaled to the level that maximised genuine/impostor separation
# while keeping overexposure controlled — G1 90%, G2 60%, G3 45% of the old values.
# Vein content was flat across brightness, so these trade saturation vs separation.
GUIDE_PRESETS = {
    1: [0,  216,  234,  207,  180,  126,  180,  126],   # 90% of old [240,260,230,200,140,200,140]
    2: [0,  444,  444,  402,  204,  216,  144,  342],   # 60% of old [740,740,670,340,360,240,570]
    3: [0,  945, 1120, 1264,  774,  670,  459,  616],   # 45% of old [2100,2490,2810,1720,1490,1020,1370]
}

# ── Lighting-sweep experiment ────────────────────────────────────────────────
# LIGHTING SWEEP captures the SAME finger at a ladder of LED intensities — each
# level is the selected guide's tuned preset scaled by a factor, so the light
# *shape* (per-pair balance) is preserved and only the overall power changes.
# The whole ladder is shot back-to-back in ONE insertion (finger held still), so
# the only variable between levels is brightness. Each level writes a lit+dark
# pair plus a row in sweep_log.csv with the exact PWMs and per-band brightness
# (mean / p98 / >250 saturation count), so afterwards you can plot vein content
# vs overexposure per guide and pick the knee. Tune the ladder here:
SWEEP_DIR    = "lighting_sweep"                              # output root
SWEEP_SCALES = [0.30, 0.45, 0.60, 0.75, 0.90, 1.00, 1.15, 1.30]  # × guide preset
SWEEP_SETTLE = 0.35                                          # s for LEDs to settle


class CollectApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("Data Collection")
        self.geometry("800x480+0+0")
        self.resizable(False, False)

        self._led_pwms   = None
        self._ctr        = 0
        self._led_window = None

        self._build_ui()
        self._init_camera()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=2)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Live preview ────────────────────────────────────────────────────
        self._live_panel = tk.Label(self, bg="#000000", anchor="center")
        self._live_panel.grid(row=0, column=0, sticky="nsew")

        # ── Right panel ─────────────────────────────────────────────────────
        right = tk.Frame(self, bg="#1a1a1a", padx=8, pady=6)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_columnconfigure(1, weight=1)
        right.grid_columnconfigure(2, weight=1)

        def lbl(text, row):
            tk.Label(right, text=text, bg="#1a1a1a", fg="#aaaaaa",
                     font=("Helvetica", 9, "bold")).grid(
                row=row, column=0, columnspan=3, sticky="w", pady=(5, 0))

        def radios(var, values, row):
            for col, v in enumerate(values):
                tk.Radiobutton(right, text=str(v), value=str(v), variable=var,
                               bg="#1a1a1a", fg="white", selectcolor="#333333",
                               activebackground="#1a1a1a").grid(
                    row=row, column=col, sticky="w")

        # Participant
        lbl("PARTICIPANT", 0)
        self._participant_var = tk.StringVar(value="P1")
        tk.Entry(right, textvariable=self._participant_var).grid(
            row=1, column=0, columnspan=3, sticky="ew", pady=(0, 2))

        # Guide
        lbl("GUIDE", 2)
        self._guide_var = tk.StringVar(value="1")
        radios(self._guide_var, [1, 2, 3], 3)

        # Session
        lbl("SESSION", 4)
        self._session_var = tk.StringVar(value="1")
        radios(self._session_var, [1, 2], 5)

        # Hand
        lbl("HAND", 6)
        self._hand_var = tk.StringVar(value="L")
        radios(self._hand_var, ["L", "R"], 7)

        # Finger
        lbl("FINGER", 8)
        self._finger_var = tk.StringVar(value="Index")
        radios(self._finger_var, ["Index", "Middle", "Ring"], 9)

        # Capture number
        lbl("CAPTURE", 10)
        self._capture_var = tk.StringVar(value="1")
        for col, c in enumerate(["1", "2"]):
            tk.Radiobutton(right, text=f"C{c}", value=c, variable=self._capture_var,
                           bg="#1a1a1a", fg="white", selectcolor="#333333",
                           activebackground="#1a1a1a").grid(row=11, column=col, sticky="w")

        # Counter
        self._ctr_label = tk.Label(right, text="Saved: 0", bg="#1a1a1a",
                                   fg="#00ff88", font=("Helvetica", 12, "bold"))
        self._ctr_label.grid(row=12, column=0, columnspan=3, pady=(4, 2))

        # Keep LEDs on toggle
        self._keep_leds_var = tk.BooleanVar(value=False)
        tk.Checkbutton(right, text="Keep LEDs on", variable=self._keep_leds_var,
                       bg="#1a1a1a", fg="white", selectcolor="#333333",
                       activebackground="#1a1a1a", activeforeground="white").grid(
            row=13, column=0, columnspan=3, sticky="w")

        # Per-guide LED presets — apply that guide's tuned PWMs (sits where ADJUST LEDS was)
        for col, g in enumerate([1, 2, 3]):
            tk.Button(right, text=f"G{g}",
                      command=lambda g=g: self._apply_guide_preset(g)).grid(
                row=14, column=col, sticky="ew", padx=1, pady=3)

        self._btn_led_ctrl = tk.Button(right, text="LED CTRL",
                                       command=self._open_led_control)
        self._btn_led_ctrl.grid(row=15, column=0, columnspan=3, sticky="ew", pady=3)

        self._btn_capture = tk.Button(right, text="CAPTURE",
                                      command=self._capture,
                                      font=("Helvetica", 12, "bold"),
                                      bg="#005500", fg="white",
                                      activebackground="#008800")
        self._btn_capture.grid(row=16, column=0, columnspan=3, sticky="ew", pady=3)

        self._btn_sweep = tk.Button(right, text="LIGHTING SWEEP",
                                    command=self._start_sweep,
                                    font=("Helvetica", 11, "bold"),
                                    bg="#553300", fg="white",
                                    activebackground="#aa6600")
        self._btn_sweep.grid(row=17, column=0, columnspan=3, sticky="ew", pady=3)

        self._status = tk.Label(right, text="Ready", bg="#1a1a1a",
                                fg="#aaaaaa", wraplength=180)
        self._status.grid(row=18, column=0, columnspan=3, pady=(4, 0))

    def _init_camera(self):
        self._picam2 = Picamera2()
        config = self._picam2.create_still_configuration()
        self._picam2.configure(config)
        self._picam2.set_controls({
            "ExposureTime": 15000,
            "AeEnable":     False,
            "AnalogueGain": 1.0,
        })
        self._picam2.start()

        self._stop = threading.Event()
        self._raw_frame = None
        threading.Thread(target=self._video_loop, daemon=True).start()

    # ── Live video ───────────────────────────────────────────────────────────

    def _video_loop(self):
        try:
            while not self._stop.is_set():
                frame = self._picam2.capture_array()
                self._raw_frame = frame
                img   = Image.fromarray(frame).resize((LIVE_W, LIVE_H))
                img   = ImageOps.mirror(img)
                photo = ImageTk.PhotoImage(img)
                self._live_panel.configure(image=photo)
                self._live_panel.image = photo
        except RuntimeError:
            pass

    # ── Manual per-pair LED control (popup) ────────────────────────────────────

    def _open_led_control(self):
        if self._led_window is not None and self._led_window.winfo_exists():
            self._led_window.lift()
            return

        if self._led_pwms is None:
            self._led_pwms = [0] * NUM_PAIRS

        win = tk.Toplevel(self)
        win.title("LED Control")
        win.configure(bg="#1a1a1a")
        self._led_window = win

        def make_setter(pair_idx, val_label):
            def _on_change(value):
                pwm = int(float(value))
                self._led_pwms[pair_idx] = pwm
                val_label.config(text=str(pwm))
                threading.Thread(target=_set_pair, args=(pair_idx, pwm),
                                 daemon=True).start()
            return _on_change

        tk.Label(win, text="Per-pair PWM (0=fingertip … 7=wrist)",
                 bg="#1a1a1a", fg="white",
                 font=("Helvetica", 11, "bold")).grid(
            row=0, column=0, columnspan=3, pady=(8, 6), padx=8)

        for i in range(NUM_PAIRS):
            tk.Label(win, text=f"Pair {i}", bg="#1a1a1a", fg="white",
                     width=7, anchor="w").grid(row=i + 1, column=0, padx=(8, 2), pady=2)

            val_label = tk.Label(win, text=str(self._led_pwms[i]),
                                 bg="#1a1a1a", fg="#00ff88", width=5)
            val_label.grid(row=i + 1, column=2, padx=(2, 8))

            slider = ttk.Scale(win, from_=0, to=PWM_MAX, orient="horizontal",
                               length=320, command=make_setter(i, val_label))
            slider.set(self._led_pwms[i])
            slider.grid(row=i + 1, column=1, sticky="ew", pady=2)
            # print PWM + measured brightness when you let go of a slider
            slider.bind("<ButtonRelease-1>", lambda e: self._print_led_readout())

        def all_off():
            for i in range(NUM_PAIRS):
                self._led_pwms[i] = 0
            turn_off_all()
            win.destroy()
            self._led_window = None

        tk.Button(win, text="PRINT VALUES", command=self._print_led_readout).grid(
            row=NUM_PAIRS + 1, column=0, columnspan=3, sticky="ew", padx=8, pady=(8, 2))
        tk.Button(win, text="ALL OFF", command=all_off).grid(
            row=NUM_PAIRS + 2, column=0, columnspan=3, sticky="ew", padx=8, pady=(2, 8))

        win.protocol("WM_DELETE_WINDOW",
                     lambda: (win.destroy(), setattr(self, "_led_window", None)))

    def _print_led_readout(self):
        """Capture one frame and print per-band PWM + measured brightness (mean / p98 /
        >250 count) over the finger region, so you can dial the sliders and read off
        good values."""
        def _run():
            time.sleep(0.12)                       # let the LED write settle
            means, p98s, counts = band_report(self._picam2.capture_array())
            print(f"[LED CTRL] pwm : {self._led_pwms}")
            print(f"           mean: {[f'{v:.0f}' for v in means]}")
            print(f"           p98 : {[f'{v:.0f}' for v in p98s]}")
            print(f"           >250: {counts}")
        threading.Thread(target=_run, daemon=True).start()

    # ── Per-guide LED presets ──────────────────────────────────────────────────

    def _apply_guide_preset(self, guide):
        """Apply the stored PWM preset for a guide and set the guide label to match."""
        pwms = list(GUIDE_PRESETS[guide])
        self._led_pwms = pwms
        self._guide_var.set(str(guide))
        threading.Thread(target=lambda: restore_leds(pwms), daemon=True).start()
        self._status.config(text=f"Guide {guide} preset applied")
        print(f"[GUIDE {guide}] preset PWMs: {pwms}")

    # ── Capture ───────────────────────────────────────────────────────────────

    def _capture(self):
        name    = self._participant_var.get().strip().replace(" ", "").lower() or "p"
        hand    = self._hand_var.get()              # L / R
        finger  = self._finger_var.get().lower()    # index/middle/ring
        guide   = self._guide_var.get()             # 1/2/3
        session = self._session_var.get()           # 1/2
        cap     = self._capture_var.get()           # 1/2

        save_dir = os.path.join("data", f"G{guide}")
        os.makedirs(save_dir, exist_ok=True)

        label = f"{name}_{hand}H-{finger}_G{guide}_S{session}_C{cap}"
        base  = os.path.join(save_dir, label)
        self._ctr += 1

        self._btn_capture.config(state="disabled", text="...")
        self._status.config(text="Capturing…")

        # Dark frame
        turn_off_all()
        time.sleep(0.15)
        dark = self._picam2.capture_array()

        # Lit frame
        if self._led_pwms is not None:
            restore_leds(self._led_pwms)
        else:
            self._status.config(text="⚠ LEDs not adjusted")
        time.sleep(0.3)
        lit = _capture_averaged(self._picam2)
        if not self._keep_leds_var.get():
            turn_off_all()

        # Save
        ok_dark = cv2.imwrite(f"{base}_dark.png", dark)
        ok_lit  = cv2.imwrite(f"{base}_lit.png",  lit)

        if ok_dark and ok_lit:
            self._ctr_label.config(text=f"Saved: {self._ctr}")
            self._status.config(text=f"✓ {os.path.basename(base)}")
            print(f"Saved {base}_dark.png + _lit.png")
        else:
            self._status.config(text="✗ Write failed")
            print(f"[ERROR] Could not write to {base}")

        self._btn_capture.config(state="normal", text="CAPTURE")

    # ── Lighting sweep ─────────────────────────────────────────────────────────

    def _start_sweep(self):
        """Capture the current finger across SWEEP_SCALES (one insertion, finger
        held still). Runs in a worker thread so the live preview stays responsive."""
        name    = self._participant_var.get().strip().replace(" ", "").lower() or "p"
        hand    = self._hand_var.get()
        finger  = self._finger_var.get().lower()
        guide   = int(self._guide_var.get())
        session = self._session_var.get()

        base = list(GUIDE_PRESETS[guide])          # tuned light shape for this guide
        save_dir = os.path.join(SWEEP_DIR, f"G{guide}")
        os.makedirs(save_dir, exist_ok=True)
        log_path = os.path.join(save_dir, "sweep_log.csv")

        def _run():
            self._btn_sweep.config(state="disabled", text="SWEEPING…")
            self._btn_capture.config(state="disabled")

            # One dark frame per insertion (LEDs off ⇒ identical for every level).
            turn_off_all()
            time.sleep(0.15)
            dark = self._picam2.capture_array()

            new_log = not os.path.exists(log_path)
            with open(log_path, "a") as log:
                if new_log:
                    log.write("label,guide,session,level,scale_pct,pwms,"
                              "band_mean,band_p98,band_over250\n")
                for i, scale in enumerate(SWEEP_SCALES, start=1):
                    pct  = int(round(scale * 100))
                    pwms = [min(PWM_MAX, int(round(p * scale))) for p in base]
                    label = (f"{name}_{hand}H-{finger}_G{guide}"
                             f"_S{session}_L{i:02d}_s{pct:03d}")
                    base_path = os.path.join(save_dir, label)

                    self._status.config(text=f"Sweep {i}/{len(SWEEP_SCALES)} — {pct}%")
                    restore_leds(pwms)
                    time.sleep(SWEEP_SETTLE)
                    lit = _capture_averaged(self._picam2)

                    means, p98s, counts = band_report(lit)   # brightness/overexposure
                    ok = (cv2.imwrite(f"{base_path}_lit.png",  lit) and
                          cv2.imwrite(f"{base_path}_dark.png", dark))
                    if ok:
                        self._ctr += 1
                        self._ctr_label.config(text=f"Saved: {self._ctr}")
                    log.write(f"{label},{guide},{session},{i},{pct},"
                              f"{'|'.join(map(str, pwms))},"
                              f"{'|'.join(f'{v:.0f}' for v in means)},"
                              f"{'|'.join(f'{v:.0f}' for v in p98s)},"
                              f"{'|'.join(map(str, counts))}\n")
                    log.flush()
                    print(f"[SWEEP] {label}  pwms={pwms}  >250={counts}")

            if not self._keep_leds_var.get():
                turn_off_all()
            self._status.config(text=f"✓ sweep done — {len(SWEEP_SCALES)} levels → {save_dir}/")
            self._btn_sweep.config(state="normal", text="LIGHTING SWEEP")
            self._btn_capture.config(state="normal")

        threading.Thread(target=_run, daemon=True).start()


if __name__ == "__main__":
    app = CollectApp()
    app.mainloop()
