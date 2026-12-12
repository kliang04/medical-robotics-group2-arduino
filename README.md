# Group 2 pen plotter

[中文版](README_zh.md) · [User manual (PDF)](<User Manual/User_Manual.pdf>) · [User manual (Markdown)](<User Manual/User_Manual.md>)

Axis A moves the carriage up and down on the paper (Y). Axis B swings the pen right and left (X). USB powers the UNO R4 WiFi and encoders. The black 12 V plug powers the motors through the L298N. The two supplies share ground. [Wiring diagram (PNG)](Wiring/wiring-diagram-en.png) · [Vector diagram](Wiring/wiring-diagram-en.svg)

## Quick start

1. Unplug the black 12 V plug and raise the pen. Use the board already flashed with `BB12D997`, or upload the [PlotterController sketch](Arduino/PlotterController/PlotterController.ino) over USB in Arduino IDE with **Arduino UNO R4 WiFi** selected.
2. Double-click `Plotter_GUI.exe` in [Releases/Item_36_GUI_2026-12-10/](../Releases/Item_36_GUI_2026-12-10/Plotter_GUI.exe). From source, run `python plotter.py` in [Python](Python/README.md).
3. With 12 V still unplugged, select the UNO (`COM4` on the lab bench) and click **Connect**. Check `Status` (`Connected · Run unavailable`), `IDLE`, and zero PWM on both axes. With hands clear, reconnect 12 V. Set each axis to 2 counts and tap ↑ A+, ↓ A−, → B+, ← B− to verify the directions.
4. On first connection (or when the local profile is empty and the board UID matches), align both physical marks and click **Reuse at marks** to write and activate the workspace; or click **Recalibrate assembly** to run the 5-step wizard (**1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply**). Click the white canvas to pick points, **Preview** it, then **Run** with the pen raised first. For unexpected motion, press **STOP**. If stopping is uncertain (`STOP unconfirmed · Unplug 12 V`), unplug 12 V immediately.

| What you want to do | Where to go |
| --- | --- |
| Draw and record | [User manual](<User Manual/User_Manual.pdf>) · Canvas point / polyline, **Exp 2: Square 2 mm**, 1–40 mm **Square side (mm)**, mirrors, **Return to zero**, and CSV replay. |
| Compare inverse kinematics for the individual report | [Python/compare_ik.py](Python/compare_ik.py) runs offline. |
| Run automated tests or find a module | `python -m unittest discover -p "test_*.py"` in `Python/` runs the full D suite (196/196, tests in [Tests](Tests)) · [Python files and test command](Python/README.md). |
