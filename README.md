# ThermalM256

Tools for reading the **AMPBANK M256** USB thermal camera (256x192 sensor) on a
Windows PC, plus an Android/Java core and the original Raspberry Pi reader it is
based on.

## Repository layout

| Folder | Content |
|---|---|
| `src/` | `M256_PC.py` - Windows PC reader (OpenCV): live thermal view, colormaps, blur/contrast, video recording, snapshot (PNG) and full temperature matrix export (CSV + raw frame dump). |
| `android/` | `M256ThermalCore.java` - Android/Java engine that parses one raw 386-row UVC frame into a 192x256 Celsius matrix, min/max/avg statistics and a visual bitmap; CSV/PNG export. |
| `original/` | `M256.py` - original Raspberry Pi reader (Ivan Gordeyev, based on Les Wright's PyThermalCamera), its Apache 2.0 `LICENSE` and the upstream archive. |
| `docs/` | `WINDOWS_ADAPTATION.md` - frame layout and temperature formula found on Windows (MSMF vs. DSHOW backends); `stavprojektu.md` - project status (Czech). |
| `data/samples/` | Example captures from 2026-05-12: temperature matrix (`*_matrix_*.csv`), raw frame (`*_raw_dump_*.bin`, 197,632 bytes) and snapshot (`*_snap_*.png`). |

## Quick start (Windows)

```bat
python -m venv venv
venv\Scripts\pip install opencv-python numpy
venv\Scripts\python src\M256_PC.py
```

Set `FORCE_CAMERA_INDEX` at the top of `src/M256_PC.py` to your camera index
(or `None` for auto-detect). Output files are written to the current directory.

### Key bindings

| Key | Action |
|---|---|
| `a` / `z` | Increase / decrease blur |
| `s` / `x` | Contrast |
| `d` / `c` | Interpolated scale |
| `f` / `v` | Floating label threshold |
| `r` / `t` | Start / stop recording |
| `p` | Snapshot (PNG) |
| `k` | Save temperature matrix (CSV + raw dump) |
| `m` | Cycle colormaps |
| `h` | Toggle HUD |
| `ESC` | Exit |

## Frame format (summary)

The camera delivers 386 rows x 256 px x 2 bytes:

- rows 0-191: visual image (YUYV),
- rows 192-193: metadata (skipped),
- rows 194-385: thermal data, 16-bit little-endian, `T[C] = raw / 64 - 273.15`.

Details in [docs/WINDOWS_ADAPTATION.md](docs/WINDOWS_ADAPTATION.md).

## Credits and license

Based on [PyThermalCamera](https://github.com/leswright1977/PyThermalCamera) by
Les Wright and the Raspberry Pi M256 adaptation by Ivan Gordeyev, both under the
Apache License 2.0 (see `original/LICENSE`).

## Git upload

`git_push.bat ["commit message"]` - stages all changes, commits and pushes to
`origin` (https://github.com/MartinRaSt/ThermalM256).
