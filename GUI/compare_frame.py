import os
import time
import threading
import tkinter as tk
from tkinter import ttk
from tkinter.messagebox import showwarning
import numpy as np
from PIL import Image, ImageTk, ImageOps

from utils.led_control import (turn_off_all, restore_leds, _set_pair,
                               NUM_PAIRS, PWM_MAX, band_report)
from utils.config import ROI_X0, ROI_Y0, ROI_X1, ROI_Y1, ROI_W, ROI_H

N_LIT_FRAMES = 8   # frames averaged for the lit capture (matches demo.m spirit)


def _capture_averaged(picam2, n=N_LIT_FRAMES):
    """Capture n frames and return their average as uint8 — reduces sensor noise by √n."""
    acc = picam2.capture_array().astype(np.float32)
    for _ in range(n - 1):
        acc += picam2.capture_array().astype(np.float32)
    return (acc / n).astype(np.uint8)


ROI_ASPECT = ROI_W / ROI_H

# Display sizes
LIVE_W  = 370
LIVE_H  = int(LIVE_W / ROI_ASPECT)   # 200

PROBE_W = 320
PROBE_H = int(PROBE_W / ROI_ASPECT)  # 173

TPL_W   = 310
TPL_H   = 145


class CompareFrame(ttk.Frame):

    def __init__(self, parent, style_arg, video_frame):
        super().__init__(parent, style=style_arg)
        self._video_frame   = video_frame
        self._probe_lit     = None
        self._probe_dark    = None
        self._probe_veins   = None
        self._displayed_tpl = None

        self._build_ui()
        self._live_loop()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=9)
        self.grid_rowconfigure(1, weight=1)

        # ── Left column: live preview ──────────────────────────────────────
        live_frame = ttk.LabelFrame(self, text="LIVE")
        live_frame.grid(column=0, row=0, sticky="nsew", padx=4, pady=4)
        live_frame.grid_rowconfigure(0, weight=1)
        live_frame.grid_columnconfigure(0, weight=1)
        self._live_panel = tk.Label(live_frame, bg="#000000", anchor="center")
        self._live_panel.grid(sticky="nsew")

        # ── Right column: probe (top) + template (bottom) ─────────────────
        right_frame = tk.Frame(self)
        right_frame.grid(column=1, row=0, sticky="nsew")
        right_frame.grid_columnconfigure(0, weight=1)
        right_frame.grid_rowconfigure(0, weight=1)
        right_frame.grid_rowconfigure(1, weight=1)

        probe_lf = ttk.LabelFrame(right_frame, text="PROBE")
        probe_lf.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 2))
        probe_lf.grid_rowconfigure(0, weight=1)
        probe_lf.grid_columnconfigure(0, weight=1)
        self._probe_panel = tk.Label(probe_lf, bg="#222222", anchor="center",
                                     text="Capture a probe", fg="#666666")
        self._probe_panel.grid(sticky="nsew")

        tpl_lf = ttk.LabelFrame(right_frame, text="TEMPLATE")
        tpl_lf.grid(row=1, column=0, sticky="nsew", padx=4, pady=(2, 4))
        tpl_lf.grid_rowconfigure(0, weight=1)
        tpl_lf.grid_columnconfigure(0, weight=1)
        self._tpl_panel = tk.Label(tpl_lf, bg="#222222", anchor="center",
                                   text="Set template\nin Capture tab",
                                   fg="#666666", justify="center")
        self._tpl_panel.grid(sticky="nsew")

        # ── Button bar ─────────────────────────────────────────────────────
        btn_frame = tk.Frame(self)
        btn_frame.grid(column=0, row=1, columnspan=2, sticky="ew")
        for i in range(6):
            btn_frame.grid_columnconfigure(i, weight=1)

        self._btn_leds = tk.Button(btn_frame, text="ADJUST LEDS",
                                   command=self._adjust_leds_async)
        self._btn_leds.grid(column=0, row=0, sticky="ew", padx=2)

        self._btn_led_ctrl = tk.Button(btn_frame, text="LED CTRL",
                                       command=self._open_led_control)
        self._btn_led_ctrl.grid(column=1, row=0, sticky="ew", padx=2)

        self._btn_capture = tk.Button(btn_frame, text="CAPTURE",
                                      command=self._capture_async)
        self._btn_capture.grid(column=2, row=0, sticky="ew", padx=2)

        self._btn_set_tpl = tk.Button(btn_frame, text="SET AS TEMPLATE",
                                      command=self._set_template_async, state="disabled")
        self._btn_set_tpl.grid(column=3, row=0, sticky="ew", padx=2)

        self._btn_probe = tk.Button(btn_frame, text="PROBE",
                                    command=self._probe_async, state="disabled")
        self._btn_probe.grid(column=4, row=0, sticky="ew", padx=2)

        self._score_label = tk.Label(btn_frame, text="Score: ---",
                                     font=("Helvetica", 11, "bold"))
        self._score_label.grid(column=5, row=0, sticky="ew", padx=2)

        self._led_window = None

    # -----------------------------------------------------------------------
    # Live loop
    # -----------------------------------------------------------------------

    def _live_loop(self):
        # Always update live panel
        frame = self._video_frame.video_frame
        if frame is not None:
            try:
                cropped = frame[ROI_Y0:ROI_Y1, ROI_X0:ROI_X1]
                img     = Image.fromarray(cropped).resize(
                              (LIVE_W, LIVE_H), Image.LANCZOS)
                img     = ImageOps.mirror(img)
                photo   = ImageTk.PhotoImage(img)
                self._live_panel.configure(image=photo)
                self._live_panel.image = photo
            except Exception:
                pass

        # Poll for template updates
        tpl = self._video_frame._tpl_veins
        if tpl is not self._displayed_tpl:
            self._displayed_tpl = tpl
            self._show_veins(self._tpl_panel, tpl, TPL_W, TPL_H,
                             placeholder="Set template\nin Capture tab")

        self.after(50, self._live_loop)

    # -----------------------------------------------------------------------
    # Manual per-pair LED control (popup)
    # -----------------------------------------------------------------------

    def _open_led_control(self):
        # Bring existing window to front instead of opening a second one
        if self._led_window is not None and self._led_window.winfo_exists():
            self._led_window.lift()
            return

        if self._video_frame._led_pwms is None:
            self._video_frame._led_pwms = [0] * NUM_PAIRS

        win = tk.Toplevel(self)
        win.title("LED Control")
        win.configure(bg="#1a1a1a")
        self._led_window = win

        def make_setter(pair_idx, val_label):
            def _on_change(value):
                pwm = int(float(value))
                self._video_frame._led_pwms[pair_idx] = pwm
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

            val_label = tk.Label(win, text=str(self._video_frame._led_pwms[i]),
                                 bg="#1a1a1a", fg="#00ff88", width=5)
            val_label.grid(row=i + 1, column=2, padx=(2, 8))

            slider = ttk.Scale(win, from_=0, to=PWM_MAX, orient="horizontal",
                               length=320, command=make_setter(i, val_label))
            slider.set(self._video_frame._led_pwms[i])
            slider.grid(row=i + 1, column=1, sticky="ew", pady=2)
            # print PWM + measured brightness when you let go of a slider
            slider.bind("<ButtonRelease-1>", lambda e: self._print_led_readout())

        def all_off():
            for i in range(NUM_PAIRS):
                self._video_frame._led_pwms[i] = 0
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
        >250 count) over the finger region, so you can dial the sliders by eye."""
        def _run():
            time.sleep(0.12)                       # let the LED write settle
            means, p98s, counts = band_report(self._video_frame.picam2.capture_array())
            print(f"[LED CTRL] pwm : {self._video_frame._led_pwms}")
            print(f"           mean: {[f'{v:.0f}' for v in means]}")
            print(f"           p98 : {[f'{v:.0f}' for v in p98s]}")
            print(f"           >250: {counts}")
        threading.Thread(target=_run, daemon=True).start()

    # -----------------------------------------------------------------------
    # LED adjustment
    # -----------------------------------------------------------------------

    def _adjust_leds_async(self):
        self._btn_leds.config(state="disabled", text="ADJUSTING...")
        def _run():
            from utils.led_control import adjust_leds_demo, turn_off_all
            self._video_frame._led_pwms = adjust_leds_demo(
                self._video_frame.picam2.capture_array)
            turn_off_all()
            self.after(0, lambda: self._btn_leds.config(
                state="normal", text="ADJUST LEDS"))
        threading.Thread(target=_run, daemon=True).start()

    # -----------------------------------------------------------------------
    # Set as template
    # -----------------------------------------------------------------------

    def _set_template_async(self):
        self._btn_set_tpl.config(state="disabled", text="PROCESSING...")
        threading.Thread(target=self._set_template, daemon=True).start()

    def _set_template(self):
        try:
            save_dir = f"debug/template_{time.strftime('%Y%m%d_%H%M%S')}"
            veins = self._compute_veins(self._probe_lit, self._probe_dark,
                                        save_dir=save_dir)
            self._video_frame._tpl_veins = veins
            print("[Compare] Template set")
        except Exception as e:
            print(f"[Compare] Template error: {e}")
        finally:
            self.after(0, lambda: self._btn_set_tpl.config(
                state="normal", text="SET AS TEMPLATE"))

    # -----------------------------------------------------------------------
    # Step 1: Capture
    # -----------------------------------------------------------------------

    def _capture_async(self):
        self._btn_capture.config(state="disabled", text="CAPTURING…")
        self._btn_probe.config(state="disabled")
        self._score_label.config(text="Score: ---")
        threading.Thread(target=self._capture, daemon=True).start()

    def _capture(self):
        try:
            picam2   = self._video_frame.picam2
            led_pwms = self._video_frame._led_pwms

            turn_off_all()
            time.sleep(0.15)
            dark_arr = picam2.capture_array()

            if led_pwms is not None:
                restore_leds(led_pwms)
            else:
                print("[Compare] WARN: LEDs not adjusted")
            time.sleep(0.3)
            lit_arr = _capture_averaged(picam2)
            turn_off_all()

            self._probe_dark  = Image.fromarray(dark_arr)
            self._probe_lit   = Image.fromarray(lit_arr)
            self._probe_veins = None

            self.after(0, self._show_probe_lit)
            self.after(0, lambda: self._btn_probe.config(state="normal"))
            self.after(0, lambda: self._btn_set_tpl.config(state="normal"))
        except Exception as e:
            print(f"[Compare] Capture error: {e}")
        finally:
            self.after(0, lambda: self._btn_capture.config(state="normal", text="CAPTURE"))

    def _show_probe_lit(self):
        if self._probe_lit is None:
            return
        cropped = self._probe_lit.crop((ROI_X0, ROI_Y0, ROI_X1, ROI_Y1))
        img     = cropped.resize((PROBE_W, PROBE_H), Image.LANCZOS)
        img     = ImageOps.mirror(img)
        photo   = ImageTk.PhotoImage(img)
        self._probe_panel.configure(image=photo, text="", bg="#000000")
        self._probe_panel.image = photo

    # -----------------------------------------------------------------------
    # Step 2: Probe (process + match)
    # -----------------------------------------------------------------------

    def _probe_async(self):
        if self._video_frame._tpl_veins is None:
            showwarning("No template", "Set a template first in the Capture tab")
            return
        self._btn_probe.config(state="disabled", text="PROCESSING…")
        self._score_label.config(text="Computing…")
        threading.Thread(target=self._probe, daemon=True).start()

    def _probe(self):
        try:
            tpl_veins   = self._video_frame._tpl_veins
            save_dir    = f"debug/probe_{time.strftime('%Y%m%d_%H%M%S')}"
            probe_veins = self._compute_veins(self._probe_lit, self._probe_dark,
                                              save_dir=save_dir)
            self._probe_veins = probe_veins

            if tpl_veins.shape != probe_veins.shape:
                print(f"[Compare] Shape mismatch: tpl={tpl_veins.shape} probe={probe_veins.shape}")
                self.after(0, lambda: self._score_label.config(text="Shape mismatch"))
                return

            from Miura.MiuraMatch import MiuraMatch
            from utils.config import (MATCH_CH, MATCH_CW, MATCH_DILATION,
                                      MATCH_RATIO_ARGMAX, MATCH_EDGE_INSET)
            matcher = MiuraMatch(ch=MATCH_CH, cw=MATCH_CW, dilation=MATCH_DILATION,
                                 ratio_argmax=MATCH_RATIO_ARGMAX, edge_inset=MATCH_EDGE_INSET)
            score, t0, s0 = matcher.score(model=probe_veins, probe=tpl_veins)
            pct = score * 200
            print(f"[Compare] score={score:.4f} ({pct:.1f}%)  t0={t0} s0={s0}")

            self.after(0, lambda: self._score_label.config(text=f"Score: {pct:.1f}%"))
            self.after(0, lambda: self._show_veins(
                self._probe_panel, probe_veins, PROBE_W, PROBE_H))
        except Exception as e:
            print(f"[Compare] Probe error: {e}")
            self.after(0, lambda: self._score_label.config(text="Error"))
        finally:
            self.after(0, lambda: self._btn_probe.config(state="normal", text="PROBE"))

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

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

    def _show_veins(self, panel, veins, w, h, placeholder=""):
        if veins is None:
            panel.configure(image="", bg="#222222", text=placeholder,
                            fg="#666666", justify="center")
            panel.image = None
            return
        arr_u8 = (veins * 255).astype(np.uint8)
        img    = Image.fromarray(arr_u8, mode="L").resize((w, h), Image.LANCZOS)
        photo  = ImageTk.PhotoImage(img)
        panel.configure(image=photo, text="", bg="#000000")
        panel.image = photo
