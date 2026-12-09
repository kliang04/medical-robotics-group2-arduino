# Group 2 pen plotter

[中文版](README_zh.md) · [User manual (PDF)](<User Manual/User_Manual.pdf>) · [User manual (Markdown)](<User Manual/User_Manual.md>)

Axis A moves the carriage up and down on the paper (Y). Axis B swings the pen right and left (X). USB powers the UNO R4 WiFi and encoders. The black 12 V plug powers the motors through the L298N. The two supplies share ground. [Wiring diagram (PNG)](Wiring/wiring-diagram-en.png) · [Vector diagram](Wiring/wiring-diagram-en.svg)

## Quick start

1. Unplug the black 12 V plug and raise the pen. Use the board already flashed with `BB12D997`, or upload the [PlotterController sketch](Arduino/PlotterController/PlotterController.ino) over USB in Arduino IDE with **Arduino UNO R4 WiFi** selected.
2. Double-click `Plotter_GUI.exe` in the [V4.2 Y+ Windows bundle](../Releases/Group2_Plotter_V4.2_YPlus_Clean_2026-12-09/). From source, run `python plotter.py` in [Python](Python/README.md).
3. With 12 V still unplugged, select the UNO (`COM4` on the lab bench) and click **Connect**. Check for `IDLE` and zero PWM on both axes. With hands clear, reconnect 12 V. Set each axis to 2 counts and tap ↑ A+, ↓ A−, → B+, ← B− to verify the directions.
4. Teach the four safe travel limits and paper zero. On later starts, align both physical marks and click **Reuse at marks**. Select a job, **Preview** it, then **Run** with the pen raised first. For unexpected motion, press **STOP**. If stopping is uncertain, unplug 12 V immediately.

| What you want to do | Where to go |
| --- | --- |
| Draw and record | [User manual](<User Manual/User_Manual.pdf>) · (1,1) mm point, preset 2 mm square, custom 1–40 mm squares, mirrors, return to zero and CSV replay. |
| Compare inverse kinematics for the individual report | [Python/compare_ik.py](Python/compare_ik.py) runs offline. |
| Run automated tests or find a module | `Python/test_*.py` · [Python files and test command](Python/README.md). |
