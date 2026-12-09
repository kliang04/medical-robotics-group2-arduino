# Group 2 final demonstration

V4.1 plotter · 9 December 2026

| Task | File or folder |
| --- | --- |
| Run the plotter | For the current Y+ board (`BB12D997`), open [Python/plotter.py](Python/plotter.py). The packaged `Plotter_GUI.exe` is the operator entry point for the earlier `FFB0C0FA` release. [Release manifest](../Releases/Group2_Plotter_40mm_DONE_2026-12-09/MANIFEST.txt) |
| Compare inverse kinematics for the individual report | Run [Python/compare_ik.py](Python/compare_ik.py) offline. |
| Run automated tests | The `test_*.py` files under [Python](Python/) exercise the software and simulator. See the [test instructions](Python/README.md). |
| Follow the bench procedure | Read the [user manual](<User Manual/User_Manual.pdf>). |
| [Wiring](Wiring/) | [Motor wiring diagram](Wiring/wiring-diagram-en.svg) and a PNG for slides. The earlier [stripboard drawing](Wiring/stripboard-soldering-en.svg) is kept as a design reference. |
| [Arduino](Arduino/PlotterController/PlotterController.ino) | Dual-axis control sketch for the Arduino UNO R4 WiFi. Keep the sketch inside its `PlotterController` folder. |
| [Python](Python/README.md) | File guide for the GUI, CSV recorder, kinematics, serial protocol and travel calibration. |
| [Presentation](Presentation/) | Reserved for the final group PowerPoint. Slides are pending. |

## Offline preview

On the project laptop, open PowerShell in this `Final Demo` folder and run:

```powershell
& '..\.venv-plotter\Scripts\python.exe' '.\Python\plotter.py'
```

Select either experiment to preview its path with the board disconnected. On another computer, use Python 3.10 or newer with Tkinter and install [requirements.txt](Python/requirements.txt) in that Python environment.

## Hardware status

The Arduino and Python files are the KEATS2 software candidate. Use the [operator guide](Python/README.md) for axis-specific jogs and fault recovery. See [offline IK comparison](Python/compare_ik.py) for the individual report. Upload and powered validation require separate on-site approval.

Use a breadboard for encoder power. Connect UNO 5V to the EMG30 brown and Pololu blue leads. Connect UNO GND, both green encoder leads and L298N GND to the ground rail. The 12 V supply runs directly to the L298N. Verify B feedback in both directions after reconnecting encoder power. Confirm the measured pen clearance and rack reference before powered drawing.

[GitHub demonstration snapshot](https://github.com/kliang04/medical-robotics-group2-arduino/commit/1c60dba7ba6ebe6dd87c38519731c7d76179ddd2)
