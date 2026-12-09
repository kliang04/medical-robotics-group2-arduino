# Group 2 final demonstration

V4.1 plotter · 2 December 2026

| Folder | Contents |
| --- | --- |
| [Wiring](Wiring/) | [Motor wiring diagram](Wiring/wiring-diagram-en.svg) and a PNG for slides. The earlier [stripboard drawing](Wiring/stripboard-soldering-en.svg) is kept as a design reference. |
| [Arduino](Arduino/PlotterController/PlotterController.ino) | Dual-axis control sketch for the Arduino UNO R4 WiFi. Keep the sketch inside its `PlotterController` folder. |
| [Python](Python/plotter.py) | KEATS2 GUI, kinematics, serial protocol, travel profile, teaching wizard and dependency list. |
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
