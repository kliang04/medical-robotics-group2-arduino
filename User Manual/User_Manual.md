# V4.1 Plotter User Manual

7MRI0060 Applied Medical Robotics · Group 2 · KEATS2 · 9 December 2026

## Machine introduction

The V4.1 is a two-axis pen plotter. A geared motor moves a rack along two guides. A second motor on the moving bar swings the pen. Together they place the tip at a paper coordinate or trace a sequence of points. Pen height is set by hand.

**At the bench.** Start with the black 12 V motor plug physically disconnected and the tip clear of the paper. If motion is unexpected, press `STOP`. If the machine keeps moving or the stop cannot be confirmed, cut motor power at the black plug from a safe position. Keep hands out of the travel path.

### Identify the moving parts

| Part | What to check on the assembled plotter |
| --- | --- |
| Axis A · translation | The EMG30 pinion drives the rack on the V4.1 Top Bar. The bar slides on two guides and carries the B motor and pen. Look along both rails for binding, cable drag and obstructions. |
| Axis B · rotation | The Pololu #5222 output shaft turns a D-bore pen arm. The shaft centre to pen centre distance is 50.0 mm (`ARM_MM`). Check that the arm grips the shaft and sweeps clear of the frame. |
| Motor retention | The R10 design has a continuous beam with a removable U-shaped motor bay. Two shoulders support the bay. A separate screwless keeper secures it to the beam. The motor slide captures the gearbox and the open catch yoke retains the arm hub if it slips axially. |
| Pen retention | The R10 arm incorporates a four-jaw collet. A separate 10° tapered sleeve grips the pen. With power removed, check the keeper, yoke, sleeve and actual pen for slip. The pen barrel as well as the tip must clear the frame. |

### Relate the mechanism to the paper

Paper +X is to the right and +Y is up in the GUI. Let **s** be signed rack travel in mm and **θ** the signed arm angle from neutral. Viewed from above, A+ moves the bar toward the keyboard (+Y) and B+ swings the tip right toward the rack (+X). The nominal rack scale is 10.5π/180 ≈ 0.18326 mm per A shaft degree. The nominal B scale is 1 arm degree per shaft degree.

The **forward model** gives x = 50 sin(θ), y = s + 50[1 − cos(θ)]. Its **analytical inverse near neutral** gives θ = asin(x/50), s = y − 50[1 − cos(θ)]. Use radians for the trigonometric functions. At (1, 1) mm the model gives θ ≈ 1.146° and s ≈ 0.990 mm. Substituting these values returns the target to rounding accuracy.

The firmware counts both transitions of encoder channel A and reads channel B for direction. One output-shaft revolution is **180 counts on A** (2° per count) and **1494 on B** (about 0.241° per count). For machine counts measured from paper zero, shaft angle is +2° × ΔA and +(360°/1494) × ΔB. Raw counts and machine counts increase together on each positive jog. Raw counts wrap at 2³².

## Machine introduction · electrical connections

**Remove USB and unplug the black 12 V motor connector before changing any wire or jumper.** USB powers the UNO R4 WiFi. Its 5 V pin feeds the encoders through the breadboard. The separate 12 V supply feeds the L298N motor stage. Both circuits share a ground reference.

| Connection | Axis A · EMG30 | Axis B · Pololu #5222 |
| --- | --- | --- |
| Encoder channels A / B → UNO | Blue → D2 / purple → D10 | Yellow → D3 / white → D11 |
| Encoder supply / return | Brown → UNO 5V / green → GND | Blue → UNO 5V / green → GND |
| Motor leads → L298N | Red → OUT1 / black → OUT2 | Red → OUT3 / black → OUT4 |
| UNO direction pins → L298N | D4 → IN1 / D5 → IN2 | D7 → IN3 / D8 → IN4 |
| UNO PWM pin → L298N | D6 → ENA | D9 → ENB |

Connect supply positive to L298N VS and supply negative to L298N GND. Join UNO GND, L298N GND, supply negative and both green encoder returns. Remove the ENA and ENB jumpers for PWM control. Check the separate 5 V regulator jumper against the fitted module’s guide. Observe the connector orientation in the drawing. The blue EMG30 lead carries a signal, while the blue Pololu lead carries 5 V.

![Project wiring drawing with connector orientation, lead colours, H-bridge pins and power rails](../Wiring/wiring-diagram-en.png)

[Open the full-size vector wiring diagram](../Wiring/wiring-diagram-en.svg) · [Open the PNG](../Wiring/wiring-diagram-en.png)

## Standard operating procedure · power and first motion

### 1. Prepare the machine with motor power disconnected

The black plug is the **12 V motor supply connector**. Physically unplug it before uploading firmware, resetting after a fault or putting hands into the mechanism. For rewiring, disconnect USB as well. Secure the paper, lift the pen and place the bar in clear mid-travel with B near neutral. Look each way along the rail and through the arm sweep. Check the pen barrel, keeper, cable slack and end clearance. Locate the two physical witness marks and the UNO RESET button.

The measured-workspace release requires the matching **KEATS2 desktop application and PlotterController firmware**. To load the supplied sketch, leave the black plug out. In the Arduino IDE open `Final Demo/Arduino/PlotterController/PlotterController.ino` with `S2Travel.h` and `S2Link.h` in the same folder. Select **Arduino UNO R4 WiFi** and the board’s actual port. Upload over USB and wait for completion. Release the serial port from the IDE monitor before connecting the plotter GUI.

### 2. Prove the USB link and the stopped state

From the project’s **Final Demo** folder, launch the application on the course laptop.

```powershell
& '..\.venv-plotter\Scripts\python.exe' '.\Python\plotter.py'
```

On another Windows computer, use Python 3.10+ with Tkinter. In **Final Demo/Python**, run `python -m pip install -r requirements.txt` followed by `python plotter.py`.

Keep 12 V disconnected. Click **Refresh ports**, select the UNO port (**COM4** on the recorded lab setup), then click **Connect**. The GUI uses **115200 bps**, checks `HELLO,5,120,KEATS2,<uid>,<boot>`, sends `STOP` and matches its acknowledgement to a fresh state from the same boot. A fault-free connection means `IDLE` with both signed PWM outputs zero. The position line may show nonzero counts. If the handshake fails, stationary readings fluctuate or a fault appears, keep 12 V disconnected and use the fault guide.

### 3. Prove direction, one axis at a time

1. With the machine stationary, inspect mid-travel clearance once more, clear hands and insert the black 12 V plug. Keep the pen raised and the connector accessible.
2. Use single taps at the smallest normal preset (2 counts). Try A+ and A−, then B+ and B−. The arrow-key mapping is up/down for A+/A− and right/left for B+/B−. Check actual movement, the sign of the selected axis’s **machine** count change and no movement of the other axis. Wait for each pulse to finish, both outputs to go to zero and counts to settle.
3. Compare physical tip motion with the paper axes. The GUI shows the fixed axis directions and assumes a fitted pen. Stop if the feedback reverses, an axis sticks, the pen slips or a cable pulls tight. In a guard zone, use only the offered single inward tap. Releasing a held key stops further taps. Use `STOP` to interrupt motion.

## Standard operating procedure · teach the workspace

The **witness** (W) is a repeatable physical pose with an A mark for the bar and a B mark for the neutral arm. **Paper zero** is the tip position assigned (0, 0) on the sheet. They coincide for the first calibration. A later sheet can have a different paper zero while the witness stays fixed. Align manually only with motor power removed, or use single, clearance-checked jogs with hands clear.

### 4. Teach a new assembly

1. For a first profile, use the teaching controls after connecting. For a changed setup with a saved profile, click **Recalibrate assembly**. Fit the pen and raise it. After the A-axis firmware update, teach all five points again. The application keeps the previous calibration in its original file.
2. With B neutral, jog A towards each safe extreme, leaving visible clearance and room to coast. At rest, click **Mark A min** and **Mark A max** at their respective positions. Check the displayed counts, then choose **Confirm mark** or **Cancel**. Use machine count direction to identify each limit. Stay clear of mechanical stops.
3. Return A to a clear working position. Capture **Mark B min** and **Mark B max** in the same way. Check combinations of bar position and arm angle with the actual pen. The barrel can hit the frame between taught endpoints.
4. Align the A witness with braking room on both sides and the B arm at its neutral mark. Place the intended origin under the raised tip and click **Set paper zero**. The five marks may be taken in any order. Capturing zero last leaves the tip at the reference.
5. The wizard attempts to save and apply after the final eligible mark. Click **Save and apply** if it remains available. With the pen fitted, look for **Paper workspace active · PEN**. The GUI requires the board’s configuration echo, fresh `READY` state for the matching revision and a valid profile on disk. **Saving the five points does not start the motors.**

### 5. Choose the right setup on later starts

| Situation | Action |
| --- | --- |
| Same axis model, UNO, fitted pen, assembly and witness marks | After the USB stop check, align both physical marks and click **Reuse at marks**. This binds the current encoder readings to W. Binding elsewhere shifts the whole drawing. |
| Same assembly, fresh sheet | Bind at W first. Click **Change paper zero**, move to the new origin inside the guarded range, then click **Set paper zero**. B must be within **±2 counts** of its neutral witness. Wait for the revised profile to become active. |
| Changed arm, tool, rack engagement or lost marks | Choose **Recalibrate assembly** and teach all five points again. A replacement UNO needs a profile for its own identity. Use `python plotter.py --travel-profile PATH` with an unused JSON path for that board. |

If the last mark leaves the mechanism in a guard band, use the offered **single inward jogs** to reach the measured drawing area. A return to zero can start only from within the drawing limits. If coasting increases a stopping margin, move inward as needed, click **Save and apply** with a valid reference, then **Preview** again. After a healthy `STOP`, realign at W and click **Reuse at marks**. If the inner range is empty, leave the drives off.

## Standard operating procedure · choose a drawing

After the profile is active, select a job. Each selection previews the path from the current measured position. **Run** starts motion. When an experiment starts away from paper zero, the dashed blue leg returns the pen to (0, 0). The controller settles there before continuing the drawing in the same run. A start already at zero skips the return leg.

| GUI control | Path on the paper before mirroring |
| --- | --- |
| **Exp 1: Point (1,1) mm** | From paper zero to the target (1, 1) mm. Repeating it from the target first returns to zero. |
| **Exp 2: Square 2 mm** | Paper zero is a corner. The path visits (0, 0), (2, 0), (2, 2), (0, 2) and (0, 0) mm. |
| **Square side (mm)** | Select a whole number from **1 to 40**. Paper zero is the midpoint of the first edge. A side of S covers X = −S/2 to +S/2 and Y = 0 to S, closing at (0, 0). **Mirror Y** places it below the first edge. |
| **Return to zero** | Select it and click **Run** for a separate move to (0, 0). If already there, the GUI reports **Already at target**. Use this with the pen raised for a clean approach. |

**Mirror X** and **Mirror Y** reflect the selected coordinates and refresh the preview. Choosing a new preset or side resets both mirror settings. Set the size first and check the final orientation before clicking **Run**.

### How to tell whether a square fits

Each axis’s inner limits are its taught minimum plus the negative-direction reserve and its taught maximum minus the positive-direction reserve. B also stays within **±55° of both paper zero and the neutral witness**. The host checks straight legs, including any interior rack-travel maximum. After rounding shaft targets to 0.001°, the enclosing encoder counts must fit. The board independently checks the start and all commanded targets, and monitors measured position during the run.

On a calibrated path, legs **longer than 10 mm** use segments up to **1.5 mm**. Legs of 10 mm or less use at most **0.75 mm**. The return and drawing together must fit **120 segments and 120 s of planned motion**. Checkpoint settling adds elapsed time. If the combined job is too long, run **Return to zero** separately, then preview the drawing again. If the path itself is outside the measured area, choose a smaller side or an orientation that fits.

**Historical example (earlier A-axis convention).** The archived PEN profile had inner bounds A [−120, +135] and B [−159, +162] counts. At its paper zero these give rack travel −49.480 to +43.982 mm, arm angle −38.313° to +39.036° and paper X −30.998 to +31.491 mm. Paper Y depends on both rack travel and arm angle. Use the active profile for the machine in front of you. [Archived PEN profile](../../Backups/Milestone_Exp1_Exp2_DONE_2026-12-09/Station_Data/travel-profile.json)

## Standard operating procedure · dry run, draw and record

### 6. Dry-run the path, then draw with ink

1. With the fitted pen raised and motor power available, select the experiment or side, then check **Preview**. A disconnected GUI displays only the outline. A valid measured preview displays the job, segment count and planned time. Inspect the dashed return, the solid drawing, both mirror settings and physical clearance along the whole route.
2. Click **Run** once. Watch the bar, arm and cables as well as the screen. Blue is the plan and orange is the encoder estimate. Wait for `DONE`, zero drive and a stationary tip. Press **STOP** if the pen slips, a cable snags or an axis moves unexpectedly. For a new large size, work up from a smaller pen-up square.
3. Before lowering the pen, select **Return to zero** with the pen still raised. If a return leg appears, click **Run** and wait for `DONE`. At **Already at target** this step is complete. This avoids drawing an unwanted line from the previous endpoint back to the origin.
4. Isolate 12 V before touching the pen. Set light paper contact and check its grip. If the sheet or witness alignment moved, update the paper zero or rebind as appropriate. Restore motor power from a confirmed stopped state, with hands clear. Reselect the experiment or side, reapply any mirror setting and click **Preview**. If the dashed leg reappears, check the actual start and settling tolerance before drawing. Keep the pen raised for any return you want to exclude from the paper. Click **Run** when the path and clearance are correct.

### 7. Capture the evidence and shut down

- Measure the physical endpoint relative to the marked origin. For a square, measure its sides and the gap between start and finish. A loose pen can leave a poor paper trace even when the blue and orange curves agree.
- Each run saves a **30-column UTF-8 CSV** in `runs` beside the active profile. The default profile is `%LOCALAPPDATA%\7MRI0060\Plotter\travel-profile.json`. After an axis-model upgrade the default teaching slot is `travel-profile.y-plus.json` in the same folder. An explicitly selected older profile needs a new file path. Use **Export CSV** for a named copy.
- `PLAN` rows with `RETURN_TO_ZERO` in the `reason` column identify the approach. `SAMPLE` rows contain targets, measured angles, signed PWM and XY estimates. `EVENT` rows record outcomes such as `DONE` or `STOP`. A `GAP` event marks missing telemetry. Label the sheet with the corresponding ink-run file.
- Click **STOP** and confirm both outputs are zero. Remove the black 12 V plug and click **Disconnect**. Click **Replay CSV** and open the saved run to replay it at the original sample timing. Remove USB as well before rewiring.

**Release evidence.** Using the earlier firmware and its archived PEN profile, the simulator completed a 30 mm square in 80 segments (70.960 s planned) and a 40 mm square in 109 (94.621 s planned). The earlier hardware release recorded `DONE` for the point and the 2 mm preset. Verify the new large travel with the pen raised and measure the paper result on the fitted machine.

## Standard operating procedure · stop and recover

**If unexpected motion begins, press STOP immediately.** If the GUI is unresponsive, the plotter continues to move or the stopped state cannot be confirmed, isolate the 12 V motor supply immediately. Keep clear until all motion ceases. If safe to reach, the onboard **RESET** can interrupt a controller that does not respond. Remove motor power before inspection or restart. A board reset discards the current session and reference.

| Indication | Action at the bench |
| --- | --- |
| Operator `STOP` | Wait for the matched stop acknowledgement and zero drive on both axes. Pending moves and the active drawing permission are cleared. For a healthy stop, realign both witness marks, click **Reuse at marks** and **Preview** again. |
| `NO_FEEDBACK` | The controller saw insufficient commanded-direction progress. Isolate 12 V. Inspect the encoder supply, ground, plugs, motor connections, rack/arm freedom and clearance. If rewiring, also disconnect USB. A diagnostic can show first edge, drive-off time, peak and end counts. An edge only after cutoff does not prove powered feedback. |
| Clear after `NO_FEEDBACK` | Click **Clear fault** only after correcting the cause, a confirmed `STOP`, both outputs zero and stable counts for at least **300 ms**. Wait for `IDLE`. Restore motor power from a clear, stopped pose and verify the affected axis alone with a small jog before rebinding W. If the axis fails again before verification, `RESET_REQUIRED` can latch. Isolate power, correct the cause and press onboard RESET. |
| `PRESTART_MOTION` / `REVERSE` | The board detected a transition in a protected start interval or movement inconsistent with the requested direction. Isolate 12 V. Check for hand motion, residual motion, loose drive parts or incorrect motor/encoder wiring. Correct the cause, reset the board and repeat the USB and direction checks. |
| `COAST` / `UNSTABLE` | Travel continued beyond the allowed coast, or the encoder state failed to settle reliably. Isolate 12 V. Inspect mount, load, cable pull and encoder connections. If available, note trip, drive-off, peak and the end of the 300 ms observation. Correct the cause and use onboard RESET before recommissioning. |
| Command rejected with `LIMIT` | The request did not fit an allowed range. Check the taught bounds, stopping margins, start and approach. Use an offered inward tap only when the board is healthy and clearance is visible. Choose a fitting path, mirror if appropriate and preview again. |
| Latched `WINDOW` / `TRAVEL_LIMIT` | The measured position or observed span breached a monitored boundary. Isolate 12 V, inspect travel, witness alignment and physical clearance, then reset after correcting the cause. Reconnect, repeat the USB checks and rebind or reteach before drawing. |
| `LINK_WARNING` or other hard fault | An unconfirmed stop leaves drive state unknown. Isolate 12 V immediately. Check USB/port ownership and reconnect explicitly. If a hard board fault remains (e.g. `LINK_TIMEOUT`, `ENCODER` or `TRACKING`), correct the cause and press onboard RESET with 12 V disconnected. Repeat the USB stop check, reference and pen-up test. |

## Five-minute group demonstration

Complete the five-point calibration, direction checks and a pen-up rehearsal **before** the assessed slot. Prepare a sheet with the origin marked, a ruler and a saved rehearsal CSV. Rehearse these suggested timings with the fixed point and 2 mm presets. The assessment allows five minutes for the group demonstration, followed by ten minutes of questions.

| Time | Presenter action | Evidence to show |
| --- | --- | --- |
| 0:00–0:45 | Hardware lead identifies the printed base, rack, guides, captured B motor and pen grip. Point out the two supply paths with hands clear. | CAD/3DP and integrated wiring · 1 point |
| 0:45–1:30 | Controls lead shows both encoder readings and explains how counts become degrees. Show a saved sample with target, measured angle and signed PWM on each axis. | Closed-loop control of both motors on the assembled machine · 1 point |
| 1:30–2:30 | GUI operator selects **Exp 1: Point (1,1) mm**, previews from paper zero and clicks **Run**. A teammate shows the endpoint against the marked origin. | Single-target motion · 0.8 points |
| 2:30–4:10 | Clear the approach with a separate pen-up **Return to zero**. From paper zero, draw **Exp 2: Square 2 mm**. The hardware lead watches clearance and the paper trace. | Series of points · 0.8 points |
| 4:10–5:00 | Evidence lead compares blue plan, orange reconstruction and measured paper trace. Show the CSV, identify the analytical IK and encoder-based FK, then stop and isolate the motors. | Integrated Python GUI and kinematics · 1 point. Shared operating, observation and reporting roles · 0.4 points. |

For questions, choose one CSV sample. Show the commanded angle, measured angle and PWM for each shaft. The UNO updates the two PID loops about every **5 ms**. At a checkpoint A enters a **2°** capture band and settles within one encoder count of the nearest representable target. B settles within **±0.6°**. Both outputs stay zero for **150 ms**, with both encoders quiet over the last **50 ms**. The target and actual XY traces and the physical measurement answer different parts of the evaluation.

### Project references

- **Hardware.** [R10 Top Bar and seven-part assembly](../../CAD_Models/V4.1_Lightweight_Plate_R10/Round_10_Report.md) · [Retainer and collet part list](../../CAD_Models/V4.1_Complete_Plate_R9/Round_9_Report.md) · [Project progress and bench observations](<../../Project Progress/Progress Log.md>)
- **Controller.** [Sketch, pin map and PID](../Arduino/PlotterController/PlotterController.ino) · [Encoder, travel and fault guards](../Arduino/PlotterController/S2Travel.h) · [Serial link](../Arduino/PlotterController/S2Link.h)
- **Desktop.** [Release overview](../README.md) · [Operator notes](../Python/README.md) · [GUI and CSV](../Python/plotter.py) · [FK and IK](../Python/kinematics.py) · [Handshake and run protocol](../Python/protocol.py) · [Profile geometry](../Python/travel_profile.py) · [Teaching wizard](../Python/travel_wizard.py)
- **Assessment.** [Group Demonstration Assessment Criteria, page 1](<../../Group Demonstration Assessment Criteria.pdf>)

**Before the live session**, check the printed keeper, pen retention and clearance with the fitted pen. Use the rehearsed side length and leave time to present the physical result.
