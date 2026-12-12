#!/usr/bin/env python3
"""
AMPBANK M256 Thermal Camera Reader - PC Version (Windows)
---------------------------------------------------------
Adapted for Windows PC with USB connection.
Added functionality to save the full temperature matrix.

Original Copyright 2025 Ivan Gordeyev
Based on Les Wright's work.
"""

import cv2
import numpy as np
import time
import os

print('AMPBANK M256 Thermal Camera Reader - PC Version')
print('Based on Les Wright 21 June 2023 - original author,')
print('https://youtube.com/leslaboratory')
print('')
print('Key Bindings:')
print('')
print('a z: Increase/Decrease Blur')
print('s x: Contrast') # Changed from threshold to contrast for consistency with original f/v
print('d c: Change Interpolated scale')
print('f v: Change Threshold (Floating Label)')
print('r t: Record and Stop')
print('p : Snapshot (Image)')
print('k : Save Temperature Matrix (CSV)')
print('m : Cycle through ColorMaps')
print('h : Toggle HUD')
print('ESC: Exit')

# --- Configuration ---
# Set this to None for auto-detect, or a specific number (e.g., 1) to force a camera
FORCE_CAMERA_INDEX = 1 

# --- Camera setup ---
def find_camera():
    print("🔍 Searching for thermal camera...")
    # Try MSMF first as it seems to provide raw 1D data on this system
    for backend in [cv2.CAP_MSMF, cv2.CAP_DSHOW]:
        bname = "MSMF" if backend == cv2.CAP_MSMF else "DSHOW"
        for i in range(4):
            if FORCE_CAMERA_INDEX is not None and i != FORCE_CAMERA_INDEX:
                continue
            try:
                cap = cv2.VideoCapture(i + backend)
                if cap.isOpened():
                    cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)
                    ret, frame = cap.read()
                    if ret:
                        print(f"    [{bname}] Index {i}: Shape {frame.shape}, Dtype {frame.dtype}")
                        # MSMF: (1, 197632) or DSHOW: (386, 256, 3)
                        size = frame.size
                        if size == 197632 or frame.shape[0] in [384, 386]:
                            print(f"    ✅ Match found at index {i} ({bname})")
                            return cap, bname
                    cap.release()
            except:
                pass
    return None, None

cap, active_backend = find_camera()

if cap is None or not cap.isOpened():
    print("❌ Could not open camera.")
    raise RuntimeError("❌ Could not open any camera device.")

# --- Settings ---
base_width, base_height = 256, 192
scale = 3
newWidth, newHeight = base_width * scale, base_height * scale
alpha = 1.0
colormap = 0
rad = 0
threshold = 2
hud = True
recording = False

cv2.namedWindow('Thermal', cv2.WINDOW_GUI_NORMAL)
cv2.resizeWindow('Thermal', newWidth, newHeight)

def rec():
    now = time.strftime("%Y%m%d--%H%M%S")
    filename = f"{now}_output.avi"
    print(f"File being saved to {filename}")
    return cv2.VideoWriter(filename, cv2.VideoWriter_fourcc(*'XVID'), 25, (newWidth, newHeight))

def snapshot(heatmap):
    now = time.strftime("%Y%m%d-%H%M%S")
    filename = f"M256_snap_{now}.png"
    cv2.imwrite(filename, heatmap)
    print(f"📸 Snapshot saved: {filename}")

def save_diagnostic_package(heatmap, temps_c, raw_frame):
    now = time.strftime("%Y%m%d-%H%M%S")
    
    # 1. Save processed Image
    img_name = f"M256_snap_{now}.png"
    cv2.imwrite(img_name, heatmap)
    
    # 2. Save Temperature CSV (Human readable)
    csv_name = f"M256_matrix_{now}.csv"
    np.savetxt(csv_name, temps_c, delimiter=",", fmt="%.2f")
    
    # 3. Save RAW binary dump (Bit-exact camera data)
    raw_name = f"M256_raw_dump_{now}.bin"
    with open(raw_name, "wb") as f:
        f.write(raw_frame.tobytes())
        
    print(f"\n✅ Diagnostic package saved:")
    print(f"  🖼️ Image:  {img_name}")
    print(f"  📊 Matrix: {csv_name}")
    print(f"  📦 Raw:    {raw_name}")
    print("Please provide these files for analysis.")

while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        print("⚠️ No frame received.")
        break

    # Handle different backend data structures
    try:
        if active_backend == "MSMF" and frame.ndim == 2:
            # Raw YUYV 1D buffer (1, 197632) -> (386, 256, 2)
            raw = frame.reshape(386, 256, 2)
            im_yuyv = raw[0:192, :]
            # Thermal data starts at row 194 (skipping 2 rows of metadata/padding)
            th_raw_bytes = raw[194:386, :]
            # Reconstruct uint16: (lo << 8) | hi
            lo = th_raw_bytes[:, :, 1].astype(np.uint16)
            hi = th_raw_bytes[:, :, 0].astype(np.uint16)
            thermal_16 = (lo << 8) | hi
        else:
            # DSHOW 3-channel mess: (386, 256, 3) -> 768 bytes per row
            row_bytes = frame.reshape(frame.shape[0], -1)
            # Image: first 192 rows, first 512 bytes (256 pixels * 2 bytes YUYV)
            im_yuyv = row_bytes[0:192, 0:512].reshape(192, 256, 2)
            # Thermal: rows 194 to 386 (last 192 rows), first 512 bytes
            th_raw_bytes = row_bytes[194:386, 0:512]
            # th_raw_bytes is (192, 512) uint8, view as uint16 (256 pixels)
            thermal_16 = th_raw_bytes.view(np.uint16).reshape(192, 256)
            
    except Exception as e:
        print(f"⚠️ Data processing error: {e}")
        continue

    # --- Temperature Calculation ---
    # Formula: (val / 64.0) - 273.15
    temps_c = (thermal_16.astype(np.float32) / 64.0) - 273.15
    
    # Stats
    temp = round(float(temps_c[192//2, 256//2]), 2)
    maxtemp = round(float(temps_c.max()), 2)
    mintemp = round(float(temps_c.min()), 2)
    avgtemp = round(float(temps_c.mean()), 2)
    
    # Max pos
    max_idx = temps_c.argmax()
    mrow, mcol = divmod(max_idx, 256)
    
    if 'debug_printed' not in globals():
        print(f"🔬 DEBUG: Backend: {active_backend}, Frame Shape: {frame.shape}")
        print(f"🔬 DEBUG: Center Temp: {temp} C")
        global debug_printed
        debug_printed = True

    # Process display image
    try:
        bgr = cv2.cvtColor(im_yuyv, cv2.COLOR_YUV2BGR_YUYV)
    except:
        bgr = im_yuyv # Fallback
        
    bgr = cv2.convertScaleAbs(bgr, alpha=alpha)
    bgr = cv2.resize(bgr, (newWidth, newHeight), interpolation=cv2.INTER_CUBIC)
    if rad > 0:
        bgr = cv2.blur(bgr, (rad, rad))

    colormaps = [
        (cv2.COLORMAP_JET, 'Jet'), (cv2.COLORMAP_HOT, 'Hot'),
        (cv2.COLORMAP_MAGMA, 'Magma'), (cv2.COLORMAP_INFERNO, 'Inferno'),
        (cv2.COLORMAP_PLASMA, 'Plasma'), (cv2.COLORMAP_BONE, 'Bone'),
        (cv2.COLORMAP_SPRING, 'Spring'), (cv2.COLORMAP_AUTUMN, 'Autumn'),
        (cv2.COLORMAP_VIRIDIS, 'Viridis'), (cv2.COLORMAP_RAINBOW, 'Rainbow'),
    ]
    cmap, cmapText = colormaps[colormap % len(colormaps)]
    heatmap = cv2.applyColorMap(bgr, cmap)
    if cmapText == 'Rainbow':
        heatmap = cv2.cvtColor(heatmap, cv2.COLOR_BGR2RGB)

    # HUD
    if hud:
        cv2.rectangle(heatmap, (0, 0), (220, 190), (0, 0, 0), -1)
        info = [
            f"Avg: {avgtemp} C",
            f"Max: {maxtemp} C",
            f"Min: {mintemp} C",
            f"Colormap: {cmapText}",
            f"Contrast: {alpha}",
            f"Blur: {rad}",
            f"Scale: {scale}",
            " ",
            "m: Cycle Colormaps",
            "r/t: Record/Stop",
            "p: Snapshot",
            "k: Save Matrix (CSV)",
            "h: Toggle HUD",
            "ESC: Exit"
        ]
        for i, line in enumerate(info):
            cv2.putText(heatmap, line, (10, 16 + i * 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1, cv2.LINE_AA)

    # Crosshair for Max
    cv2.drawMarker(heatmap, (mcol * scale, mrow * scale), (0, 0, 255), cv2.MARKER_CROSS, 20, 2)
    cv2.putText(heatmap, f"MAX {maxtemp}C", (mcol * scale + 10, mrow * scale - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1, cv2.LINE_AA)

    cv2.imshow("Thermal", heatmap)

    if recording:
        videoOut.write(heatmap)

    key = cv2.waitKey(1) & 0xFF
    if key == 27:  # ESC
        break
    elif key == ord('a'):
        rad += 1
    elif key == ord('z'):
        rad = max(0, rad - 1)
    elif key == ord('s'):
        alpha = min(3.0, round(alpha + 0.1, 1))
    elif key == ord('x'):
        alpha = max(0.1, round(alpha - 0.1, 1))
    elif key == ord('d'):
        scale = min(10, scale + 1)
        newWidth, newHeight = base_width * scale, base_height * scale
        cv2.resizeWindow('Thermal', newWidth, newHeight)
    elif key == ord('c'):
        scale = max(1, scale - 1)
        newWidth, newHeight = base_width * scale, base_height * scale
        cv2.resizeWindow('Thermal', newWidth, newHeight)
    elif key == ord('f'):
        threshold += 1
    elif key == ord('v'):
        threshold = max(0, threshold - 1)
    elif key == ord('m'):
        colormap += 1
    elif key == ord('h'):
        hud = not hud
    elif key == ord('r') and not recording:
        videoOut = rec()
        recording = True
        print("🔴 Recording started")
    elif key == ord('t') and recording:
        recording = False
        videoOut.release()
        print("⏹️ Recording stopped")
    elif key == ord('p'):
        snapshot(heatmap)
    elif key == ord('k'):
        save_diagnostic_package(heatmap, temps_c, frame)

cap.release()
if recording:
    videoOut.release()
cv2.destroyAllWindows()
print("✅ Thermal Camera session ended.")
