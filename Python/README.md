**UNO R3 V4 Reference** · See [four-point calibration and centre reference](../V4_QUICKSTART.md). The instructions below apply only to the older R4.

# KEATS2 plotter software

[中文版](README_zh.md)

Double-click `Plotter_GUI.exe` in [Releases/Item_36_GUI_2026-12-10/](../../Releases/Item_36_GUI_2026-12-10/Plotter_GUI.exe) for the `BB12D997` board (built-in default profile `9478B559189A412E` also supports offline preview). To run from source, open this folder in PowerShell with Python 3.10+ and Tkinter installed.

```powershell
python -m pip install -r requirements.txt
python plotter.py
```

With the black 12 V motor plug out, select the UNO port (lab: `COM4`), click **Connect** and check for `IDLE` with both PWM outputs zero. Raise the pen, check clearance and reconnect motor power. Set both axes to 2 counts and tap one arrow at a time (↑ A+, ↓ A−, → B+, ← B−). Press **STOP** for unexpected motion. Unplug 12 V immediately if the stop is uncertain.

| Task | File or control |
| --- | --- |
| Calibrate or reuse | Align both physical marks and click **Reuse at marks** (writes and activates the workspace when the local profile is empty and UID matches). For a fresh calibration, click **Recalibrate assembly** and step through **1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply** (or **Cancel**). Use **Change paper zero** with B within ±2 counts of neutral. |
| Draw | Click the white workspace canvas to add points (single point = `Exp 1: Canvas point`, multiple = `Custom polyline`) with **Undo point** and **Clear points**, or choose **Exp 2: Square 2 mm** / **Square side (mm)** (1–40). Set **Mirror X** / **Mirror Y**, then **Preview** and **Run**. Use a separate pen-up **Return to zero** to keep the approach off the paper. |
| Review a run | Blue shows the plan, orange the encoder estimate. [run_log.py](run_log.py) records 30-column CSVs under `runs/` beside the active profile. **Export CSV** saves a copy. Disconnect before **Replay CSV**. |
| Find the source | [plotter.py](plotter.py) handles the GUI, [kinematics.py](kinematics.py) plans motion, and [protocol.py](protocol.py) talks to the UNO. [travel_wizard.py](travel_wizard.py) teaches the limits and [travel_profile.py](travel_profile.py) stores them. |
| Compare IK for the individual report | Run `python compare_ik.py --output results --csv-only` offline. [Analysis script](compare_ik.py) |
| Run software tests | With Python 3.12, Tk, and g++ on PATH, run `python -m unittest discover -p "test_*.py"` in this folder (`Python/`) to discover all 8 test modules in [../Tests](../Tests) (`196/196` tests via [test_suite.py](test_suite.py)). |

