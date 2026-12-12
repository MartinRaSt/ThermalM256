# AMPBANK M256 Thermal Camera - Windows Adaptation Guide

This document describes the technical procedure and findings required to correctly interface with the AMPBANK M256 thermal camera on a Windows PC using OpenCV.

## 1. Camera Initialization
To receive raw thermal data instead of processed RGB, the `CAP_PROP_CONVERT_RGB` property must be disabled.

```python
cap = cv2.VideoCapture(index + cv2.CAP_MSMF) # or cv2.CAP_DSHOW
cap.set(cv2.CAP_PROP_CONVERT_RGB, 0)
```

## 2. Backend Differences
- **MSMF (Media Foundation):** Often provides a flat 1D buffer of shape `(1, 197632)`. Total bytes: 197,632.
- **DSHOW (DirectShow):** Maps the 2-byte-per-pixel YUYV stream into a 3-channel BGR frame of shape `(386, 256, 3)`. This causes a data shift where every 256 pixels of data are packed into 768 bytes (interpreted by OpenCV as 256 pixels with 3 channels).

## 3. Frame Structure (386-row mode)
The camera stream on Windows typically consists of 386 rows. The data is laid out as follows:
- **Rows 0 - 191 (192 rows):** Visual Image data (YUYV format).
- **Rows 192 - 193 (2 rows):** Metadata/Padding (garbage values, must be skipped).
- **Rows 194 - 385 (192 rows):** Raw Thermal data.

## 4. Thermal Data Extraction
Each pixel in the thermal block is a 16-bit value representing temperature in Kelvin * 64.

### MSMF (1D Buffer):
Reshape the buffer to `(386, 256, 2)` then slice `[194:386, :]`.
- `lo_byte = data[:, :, 1]`
- `hi_byte = data[:, :, 0]`

### DSHOW (3-channel):
Flatten the frame to bytes and slice the first 512 bytes of rows 194-386.
- `thermal_16 = row_bytes[194:386, 0:512].view(np.uint16)`

## 5. Temperature Formula
The data is **Little-Endian**.
- **Raw Value:** `(lo_byte << 8) | hi_byte`
- **Celsius:** `(raw_value / 64.0) - 273.15`

## 6. Visual Image Processing
The image data (first 192 rows) is in YUYV format. It should be converted to BGR for display:
```python
bgr = cv2.cvtColor(im_yuyv, cv2.COLOR_YUV2BGR_YUYV)
```
