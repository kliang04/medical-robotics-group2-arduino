# Redone V3 Pen Plotter

`PlotterController/PlotterController.ino` runs the two position loops on the Arduino UNO R4 WiFi. `plotter.py` is the Python/Tkinter front end. It plans a line or a series of Cartesian targets, applies inverse kinematics before sending shaft angles, and uses forward kinematics on the encoder feedback to plot an estimate of the pen path.

## Run

From this directory with Python 3.10 or newer and Tkinter:

~~~powershell
python -m pip install -r requirements.txt
python plotter.py
~~~

**Preview** works without an Arduino or pyserial. It uses the paper origin as the start when the controller has no current reference. Enter one `X,Y` pair in mm per line. With the Arduino disconnected, the example points are `2,1` and `2,2`.

The port selector stays on the active device until the connection closes. The footer shows controller state, the last fault and the current operation separately. During an upload or run, **Stop** stays available and **Set manual zero** is disabled. **Stop requested** appears on click, and **Stopped** appears after the board acknowledges it. A serial disconnect has its own status.

Choose **Plan** to view the preview and **Encoder trace** to view the latest measured drawing. The trace shows its device, connection, manual zero and job. It freezes when the reference is lost and stays available until a new drawing starts. A rejected zero keeps the prior reference and trace. The target list shows a read-only snapshot of the sent job while upload advances with segment acknowledgements. Editing the targets or calibration marks the existing preview out of date.

For hardware use, select **Arduino UNO R4 WiFi** and upload `PlotterController.ino` in Arduino IDE. Close Serial Monitor before opening the port in Python. The included firmware is for the existing L298N wiring.

| Axis | Encoder inputs | Driver inputs and PWM | Nominal output counts/revolution |
| --- | --- | --- | --- |
| A, EMG30 and rack | D2, D10 | D4, D5, D6 | 180 (nominal x2) |
| B, Pololu #5222 and pen arm | D3, D11 | D7, D8, D9 | 1494 (nominal x2) |

The firmware counts both edges of one encoder channel and reads the other for direction (x2). Devantech lists 360 counts per output-shaft revolution. The EMG30 encoder technical note identifies this as x4, so the initial x2 value is 180. Pololu specifies 12 counts per motor-shaft revolution at x4 and a 248.98:1 gearbox for #5222. This yields about 1494 counts per output-shaft revolution at x2. [Devantech EMG30 specification](https://www.robot-electronics.co.uk/htm/emg30.htm) · [EMG30 edge-count technical note](https://cdck-file-uploads-europe1.s3.dualstack.eu-west-1.amazonaws.com/arduino/original/3X/2/6/26c84cff782a8528441208dfe19b842612c1cacf.pdf#page=2) · [Pololu #5222 specification](https://www.pololu.com/product/5222#details)

For the first powered check, disengage the rack and pen arm with motor power off, and keep the pen clear. Test one axis at a time. Verify that drive and encoder directions agree, record the starting PWM in both directions, and measure raw counts for a marked output-shaft angle. A 90° turn should give about 45 counts on A and 374 on B. Confirm that B is the rear-connector Pololu #5222. The [Motor A calibration sketch](../MotorA_Calibrate/MotorA_Calibrate.ino) uses the same x2 decoding and reports raw counts.

## Offline square example

Enter these four lines and press **Preview**.

~~~text
4,0
4,4
0,4
0,0
~~~

With the nominal scales and the pen tip at the origin, the 4 × 4 mm square has 24 planned segments and 9.468 s of interpolation. The GUI estimates about 10.07 s from RUN to DONE with ideal feedback, including control ticks and four 150 ms waypoint holds. See the [offline square preview](square-4mm-preview.svg).

Use the manual zero as the paper origin. For signed rack travel `s` in mm and signed pen arm angle `θ` in radians, the paper coordinates are `x = 50 sin θ` and `y = s + 50 (1 − cos θ)`. The host converts relative counts to shaft degrees before planning from live feedback and applies the installed scales and signs to get joint units. The earlier MATLAB model takes mm and rad and returns CAD coordinates, with the manual zero at approximately (0.300, −43.202) mm. Nominal x2 encoder scales are 2.000°/count for A and 0.240964°/count for B.

## Initial hardware checks

1. Keep the pen clear of the paper and switch off motor drive power while aligning. Set the gap from the inside face of the left front rail support to the front end face of the left crossbar sleeve to the nominal **63.60 mm**. The corresponding rear gap is **49.40 mm**. Align the pen arm parallel to the rails, with the pen pointing toward the front (CAD −Y). After alignment and a complete stop, use **Set manual zero** to store both encoder references. Repeat physical referencing after reset, Stop, or a fault. [CAD zero reference](https://github.com/kliang04/medical-robotics-group2-arduino/blob/1ba3cfcbef8f4c98c5279b39c6d128fc68d71696/Project%20Progress/Manual%20Zero-2026-11-17/manual_zero_top.png)
2. Use the absolute shaft jog targets (A or B at −4° or +4° from zero) with the arm and rack clear. For A select `+1` if positive shaft feedback moves the crossbar in CAD +Y and `-1` otherwise. For B select `+1` if positive shaft feedback turns the arm counterclockwise from above and `-1` otherwise. Enter the measured absolute scales in the GUI. Nominal values are 0.18325957 mm/shaft° for A and 1 arm°/shaft° for B. The GUI defaults to these scales, leaves both signs blank and displays the corresponding paper distance per count near zero. It flags scales that differ sharply from the nominal units.
3. Verify return and small movements with the mechanism clear. Use one XY test point before sending a series. Lower the pen manually when ready to draw. Lift it manually between separate strokes.
4. Compare the encoder-derived trace with the marks on paper. Tune and measure position error on the assembled mechanism. PID is implemented in the firmware with initial P-only gains (A Kp 6.5, B Kp 6.0). The initial tracking and settling bands are A ±1° and B ±0.6° at the output shafts, with PWM caps of 100 and 50. With the nominal geometry those bands correspond separately to about 0.183 mm of rack motion and 0.52 mm of lateral motion near home. Check installed friction, backlash and feedback before tuning.

The initial path envelope is ±5 mm rack travel and ±5° pen-arm angle. Firmware shaft target limits are ±27.29° and ±5°. A measured start may lie outside the target range at an encoder count that can still settle at a boundary waypoint. The outermost such readings are ±14 counts (±28°) for A and ±23 counts (about ±5.542°) for B. In that case only intermediate setpoints that stay within the measured start and proceed inward or hold that axis are allowed until it re-enters. User waypoints must satisfy the regular target limits. An encoder-based outer trip (±30° A, ±7° B), encoder checks, and a one-second serial watchdog stop an active move. **Stop** disables the motor outputs and clears pending work. Actual stopping distance and clearance still need hardware checks.

## Bench evidence

The A drive polarity is +1 in the integrated firmware. On 18 November, the earlier −1 setting drove A opposite to a positive target on the same wiring and decoder. The corrected bench build passed a USB idle check. Verify the corrected direction with drive power and the mechanism disengaged. The GUI's A and B signs then map positive encoder readings to the paper axes.

On the same bench, B reported 1,520 counts for an estimated 365° output-shaft turn, consistent with the nominal 1,494 counts per turn. The standalone bench tuner used Kp 7, minimum PWM 40 and maximum PWM 50. For the coordinated firmware, the initial B setting is Kp 6 with a proportional output capped at PWM 50. The assembled mechanism still needs initial movement and trajectory checks. [Group 2 bench handoff](https://github.com/kliang04/medical-robotics-group2-arduino/blob/9f78b8bc644586a7da3ce5df5b758a209fa49828/Bench/2026-11-18/README.md)
## Serial data

115200 baud, newline-delimited ASCII CSV. `HELLO` returns `HELLO,2,120`. Update the host and firmware together. `PING` refreshes the link watchdog. The host uses `ZERO`, `CLEAR`, `ADD,<shaft A °>,<shaft B °>,<duration ms>,<checkpoint>`, `RUN,<start A count>,<start B count>`, and `STOP`. The checkpoint field is `1` at a user waypoint and `0` at an interpolation sample. An omitted checkpoint field defaults to `1`. The last segment must end at a checkpoint.

The host uploads one command per acknowledgement. At `RUN` the controller checks both relative counts against the counts used to plan the path. A mismatch clears the upload, reports `ERR,RUN,START_CHANGED` and requires a new physical reference. The periodic `STATE,<mode>,<A °>,<B °>,<A count>,<B count>` messages let the host recover if a run's terminal line is lost. A return to `READY` without `DONE` leaves the run result unconfirmed. A `FAULT` state disables motion until a new physical reference is set.

Both axes use a shared segment clock. The host subdivides straight Cartesian legs and checks the complete path before upload. Intermediate samples pass through on that clock. At each user waypoint both measured positions must stay in band for 150 ms before the next leg starts or the final `DONE` is emitted. `FAULT,TRACKING` reports 850 ms outside the position band without progress toward the moving setpoint. `FAULT,ENCODER` covers wrong-way feedback after the reversal grace period or 300 ms without progress while drive continuously applies at least PWM 30. A checkpoint that fails to settle within 2 s triggers `FAULT,SETTLE_TIMEOUT`.

## Verify without a board

~~~powershell
python -B -m unittest -v test_plotter test_firmware test_plotter_gui test_plotter_inputs
arduino-cli compile --fqbn arduino:renesas_uno:unor4wifi PlotterController
~~~

The firmware suite compiles the real sketch using a desktop C++17 compiler and simulates Arduino I/O, time and encoder edges. Set `CXX` to the compiler executable if needed. The original firmware at `bf29b64` reproduced the 4 mm out-and-back failure with both counts held at zero. It sent `DONE` with peak PWM values of 0 (A) and 27 (B). The current tests cover this regression, the 1 mm dead band, the A drive timer, corner settling, boundary recovery, board-side start counts, and the independent stop protections.

At the GUI review baseline `43084a7`, all 33 original tests passed on Windows (20 host and 13 firmware). Seven new Tk regression cases reproduced the reported failures before the fixes. After the fixes, all 51 offline tests passed (33 original and 18 new GUI tests). Simulated COM3 and COM9 verified the active port, reference rollover and a rejected zero. The B count sequence 0 → 8 → 0 produced the same approximately 1.68 mm out-and-back trace in one batch and in separate reads. The Stop request and acknowledgement, fault, unconfirmed result and telemetry timeout each displayed their own state.

On the laptop's 150% Windows display setting, the 760 × 490 logical-pixel Tk window kept Stop, the fault reason, operation status and encoder readout visible. The same checks passed at 1000 × 700 and in a 760 × 490 test with Tk scaling set to 2.0. The actual Tk square preview showed four corners, 24 segments and a closed path.

The previous UNO R4 WiFi clean compile and link passed with Arduino CLI 1.2.0 and Renesas UNO core 1.6.0, using 66,156 of 262,144 bytes of flash and 8,876 of 32,768 bytes of static RAM. Physical USB unplug and reconnect, the time from Stop to mechanical rest, and the paper trace are pending. Powered direction and starting PWM remain bench checks.

To rerun the original firmware regression, set `PLOTTER_FIRMWARE_SOURCE` to a copy of the v1 sketch from `bf29b64` and `PLOTTER_LEGACY_PROTOCOL` to `1`. Run `python -B -m unittest -v test_firmware.FirmwareTests.test_stationary_encoders_never_complete_out_and_back`. The old sketch is expected to fail this test by reporting `DONE`.
