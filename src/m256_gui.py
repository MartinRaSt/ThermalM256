#!/usr/bin/env python3
"""AMPBANK M256 thermal camera GUI: live view, CSV export, crosshair with temperature under the mouse."""

import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from m256_frame import HEIGHT, WIDTH, colorize, frame_to_celsius, open_camera

SCALE = 3                      # display zoom of the 256x192 sensor image
FRAME_DELAY_MS = 30            # GUI polling period for new frames
SAVE_DIR = Path(__file__).resolve().parent.parent / "results" / "captures"
COLORMAPS = {"Inferno": cv2.COLORMAP_INFERNO, "Jet": cv2.COLORMAP_JET,
             "Hot": cv2.COLORMAP_HOT, "Turbo": cv2.COLORMAP_TURBO, "Bone": cv2.COLORMAP_BONE}


class ThermalApp:
    def __init__(self, root):
        self.root = root
        root.title("M256 Thermal Viewer")
        self.cap = None
        self.temps = None          # current 192x256 Celsius matrix
        self.raw = None            # current raw frame (for bit-exact dump)
        self.mouse = None          # (x, y) canvas position or None

        bar = ttk.Frame(root, padding=4)
        bar.pack(fill="x")
        ttk.Label(bar, text="Camera index:").pack(side="left")
        self.index = tk.IntVar(value=1)
        ttk.Spinbox(bar, from_=0, to=9, width=3, textvariable=self.index).pack(side="left")
        self.btn_conn = ttk.Button(bar, text="Connect", command=self.toggle_camera)
        self.btn_conn.pack(side="left", padx=4)
        self.frozen = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Freeze", variable=self.frozen).pack(side="left", padx=4)
        ttk.Button(bar, text="Save CSV", command=self.save).pack(side="left", padx=4)
        ttk.Button(bar, text="Open CSV", command=self.open_csv).pack(side="left", padx=4)
        self.cmap = tk.StringVar(value="Inferno")
        cb = ttk.Combobox(bar, values=list(COLORMAPS), textvariable=self.cmap, width=8, state="readonly")
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.redraw())

        self.canvas = tk.Canvas(root, width=WIDTH * SCALE, height=HEIGHT * SCALE, bg="black",
                                highlightthickness=0, cursor="none")
        self.canvas.pack()
        self.img_id = self.canvas.create_image(0, 0, anchor="nw")
        self.hline = self.canvas.create_line(0, 0, 0, 0, fill="white", state="hidden")
        self.vline = self.canvas.create_line(0, 0, 0, 0, fill="white", state="hidden")
        self.label_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="black", outline="", state="hidden")
        self.label = self.canvas.create_text(0, 0, anchor="nw", fill="white",
                                             font=("Consolas", 11, "bold"), state="hidden")
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", self.on_leave)

        self.status = tk.StringVar(value="Not connected. Press Connect or Open CSV.")
        ttk.Label(root, textvariable=self.status, padding=4).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)

    # --- camera ---
    def toggle_camera(self):
        if self.cap:
            self.cap.release()
            self.cap = None
            self.btn_conn.config(text="Connect")
            return
        try:
            self.cap, backend = open_camera(self.index.get())
        except Exception as e:
            messagebox.showerror("Camera", str(e))
            return
        self.btn_conn.config(text="Disconnect")
        self.status.set(f"Connected (index {self.index.get()}, {backend}).")
        self.poll()

    def poll(self):
        if not self.cap:
            return
        ok, frame = self.cap.read()
        if not ok:
            self.toggle_camera()
            messagebox.showerror("Camera", "Camera stopped delivering frames.")
            return
        if not self.frozen.get():
            try:
                self.temps, self.raw = frame_to_celsius(frame), frame
            except ValueError as e:
                self.status.set(f"Bad frame: {e}")
            self.redraw()
        self.root.after(FRAME_DELAY_MS, self.poll)

    # --- drawing ---
    def redraw(self):
        if self.temps is None:
            return
        rgb = colorize(self.temps, COLORMAPS[self.cmap.get()])
        big = cv2.resize(rgb, (WIDTH * SCALE, HEIGHT * SCALE), interpolation=cv2.INTER_NEAREST)
        self.photo = ImageTk.PhotoImage(Image.fromarray(big))  # keep reference, Tk does not
        self.canvas.itemconfig(self.img_id, image=self.photo)
        t = self.temps
        r, c = divmod(int(t.argmax()), WIDTH)
        if self.mouse is None:
            self.status.set(f"min {t.min():.1f} C   max {t.max():.1f} C @({c},{r})   avg {t.mean():.1f} C")
        self.draw_cross()

    def draw_cross(self):
        items = (self.hline, self.vline, self.label_bg, self.label)
        if self.mouse is None or self.temps is None:
            for i in items:
                self.canvas.itemconfig(i, state="hidden")
            return
        x, y = self.mouse
        col = min(max(x // SCALE, 0), WIDTH - 1)
        row = min(max(y // SCALE, 0), HEIGHT - 1)
        temp = self.temps[row, col]
        arm = 12
        self.canvas.coords(self.hline, x - arm, y, x + arm + 1, y)
        self.canvas.coords(self.vline, x, y - arm, x, y + arm + 1)
        # keep the label inside the canvas
        lx = x + 10 if x < WIDTH * SCALE - 90 else x - 90
        ly = y + 10 if y < HEIGHT * SCALE - 30 else y - 30
        self.canvas.coords(self.label, lx, ly)
        self.canvas.itemconfig(self.label, text=f"{temp:.1f} C")
        for i in items:
            self.canvas.itemconfig(i, state="normal")
        self.canvas.coords(self.label_bg, *self.canvas.bbox(self.label))  # bbox is None while hidden
        self.status.set(f"Pixel ({col},{row}): {temp:.2f} C   min {self.temps.min():.1f}   max {self.temps.max():.1f}")

    def on_motion(self, e):
        self.mouse = (e.x, e.y)
        self.draw_cross()

    def on_leave(self, _):
        self.mouse = None
        self.draw_cross()

    # --- files ---
    def save(self):
        if self.temps is None:
            messagebox.showwarning("Save", "No data to save.")
            return
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        csv = SAVE_DIR / f"M256_matrix_{stamp}.csv"
        np.savetxt(csv, self.temps, delimiter=",", fmt="%.2f")
        cv2.imwrite(str(SAVE_DIR / f"M256_snap_{stamp}.png"),
                    cv2.cvtColor(colorize(self.temps, COLORMAPS[self.cmap.get()]), cv2.COLOR_RGB2BGR))
        if self.raw is not None:
            self.raw.tofile(SAVE_DIR / f"M256_raw_dump_{stamp}.bin")
        self.status.set(f"Saved {csv}")

    def open_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")], initialdir=SAVE_DIR if SAVE_DIR.exists() else None)
        if not path:
            return
        try:
            temps = np.loadtxt(path, delimiter=",", dtype=np.float32)
            if temps.shape != (HEIGHT, WIDTH):
                raise ValueError(f"expected {HEIGHT}x{WIDTH} matrix, got {temps.shape}")
        except Exception as e:
            messagebox.showerror("Open CSV", str(e))
            return
        if self.cap:
            self.toggle_camera()
        self.temps, self.raw = temps, None
        self.redraw()
        self.status.set(f"Loaded {path}")

    def close(self):
        if self.cap:
            self.cap.release()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ThermalApp(root)
    root.mainloop()
