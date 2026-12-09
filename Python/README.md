# KEATS2 plotter software

[中文版](README_zh.md)

Double-click `Plotter_GUI.exe` in the V4.2 Y+ Windows bundle for the `BB12D997` board. To run from source, open this folder in PowerShell with Python 3.10+ and Tkinter installed.

```powershell
python -m pip install -r requirements.txt
python plotter.py
```

With the black 12 V motor plug out, select the UNO port (lab: `COM4`), click **Connect** and check for `IDLE` with both PWM outputs zero. Raise the pen, check clearance and reconnect motor power. Set both axes to 2 counts and tap one arrow at a time (↑ A+, ↓ A−, → B+, ← B−). Press **STOP** for unexpected motion. Unplug 12 V immediately if the stop is uncertain.

| Task | File or control |
| --- | --- |
| Calibrate or reuse | Mark the four safe limits and paper zero. Use **Save and apply** if offered. On later starts, align both physical marks and select **Reuse at marks**. |
| Draw | Select the (1,1) mm point, preset 2 mm square or a **Square side (mm)** of 1–40. Set mirrors, then **Preview** and **Run**. Use a separate pen-up **Return to zero** to keep the approach off the paper. |
| Review a run | Blue shows the plan, orange the encoder estimate. [run_log.py](run_log.py) records 30-column CSVs under `runs/` beside the active profile. **Export CSV** saves a copy. Disconnect before **Replay CSV**. |
| Find the source | [plotter.py](plotter.py) handles the GUI, [kinematics.py](kinematics.py) plans motion, and [protocol.py](protocol.py) talks to the UNO. [travel_wizard.py](travel_wizard.py) teaches the limits and [travel_profile.py](travel_profile.py) stores them. |
| Compare IK for the individual report | Run `python compare_ik.py --output results --csv-only` offline. [Analysis script](compare_ik.py) |
| Run software tests | `test_*.py` covers the software and simulator. In the development tree’s `Plotter` folder, with Python 3.12, Tk and g++ on PATH, run `python -m unittest discover -p "test_*.py"`. |

The development tree also contains the S1 maintenance tests (`test_commissioning_*.py`).
