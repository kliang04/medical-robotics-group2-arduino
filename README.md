# Group 2 drawing robot · V4 Final

[Download V4 Final for Windows](https://github.com/kliang04/medical-robotics-group2-arduino/releases/tag/v4-final-x) · The presentation version refers to the mechanical design. Internal firmware and calibration identifiers retain V5 for compatibility.

On Windows, run **Plotter_GUI_V4_50mm.exe** from the V4 Final package. The live display shows A travel in mm and B angle from centre in degrees.

The current build uses an **Arduino UNO R3** and a 50 mm pen arm. Start with the [V4 Final setup and calibration guide](V4_QUICKSTART.md) in English and Chinese. [中文版](README_zh.md)

| Component | Source |
| --- | --- |
| Arduino sketch and controller | [PlotterV5.ino](Arduino/PlotterV5/PlotterV5.ino) · [Controller.h](Arduino/PlotterV5/Controller.h) |
| Python GUI and drawing canvas | [plotter.py](Python/plotter.py) · [canvas_v5.py](Python/canvas_v5.py) |
| Kinematics and serial communication | [kinematics.py](Python/kinematics.py) · [protocol.py](Python/protocol.py) |
| Offline tests | [V4 Final simulator tests](Tests/test_v5.py) · [Full suite](Python/test_suite.py) |

## Run the GUI

With Python 3.12 and Tk installed, run these commands from the repository root.

```powershell
python -m pip install -r Python/requirements.txt
python Python/plotter.py
```

You can preview paths offline. Before driving the robot, use the matching UNO R3 firmware, lift the pen and verify the four travel limits on the actual assembly. The GUI moves directly to the first point and does not lift the pen automatically.

The older PlotterController and MidspanCommission sketches, manuals and wiring diagrams belong to [V4.3 on UNO R4](https://github.com/kliang04/medical-robotics-group2-arduino/tree/v4.3-gui). Use the V4 Final guide for the current machine.

[Angle convention and worked example](V4_QUICKSTART.md#v4-arm-angle-and-coordinates)
