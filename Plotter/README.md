# Redone V3 Pen Plotter

`PlotterController/PlotterController.ino` runs the two position loops on the Arduino UNO R4 WiFi. `plotter.py` is the Python/Tkinter front end. It plans a line or a series of Cartesian targets, applies inverse kinematics before sending shaft angles, and uses forward kinematics on the encoder feedback to plot an estimate of the pen path.

## Run

From this directory with Python 3.10 or newer and Tkinter:

~~~powershell
python -m pip install -r requirements.txt
python plotter.py
~~~

**Preview** works without an Arduino or pyserial. It uses the paper origin as the start when the controller has no current reference. Enter one `X,Y` pair in mm per line. With the Arduino disconnected, the example points are `2,1` and `2,2`.

For hardware use, select **Arduino UNO R4 WiFi** and upload `PlotterController.ino` in Arduino IDE. Close Serial Monitor before opening the port in Python. The included firmware is for the existing L298N wiring.

| Axis | Encoder inputs | Driver inputs and PWM | Nominal output counts/revolution |
| --- | --- | --- | --- |
| A, EMG30 and rack | D2, D10 | D4, D5, D6 | 180 (nominal x2) |
| B, Pololu #5222 and pen arm | D3, D11 | D7, D8, D9 | 1494 (nominal x2) |

The firmware counts both edges of one encoder channel and reads the other for direction (x2). Devantech lists 360 counts per output-shaft revolution. The EMG30 encoder technical note identifies this as x4, so the initial x2 value is 180. Pololu specifies 12 counts per motor-shaft revolution at x4 and a 248.98:1 gearbox for #5222. This yields about 1494 counts per output-shaft revolution at x2. [Devantech EMG30 specification](https://www.robot-electronics.co.uk/htm/emg30.htm) · [EMG30 edge-count technical note](https://cdck-file-uploads-europe1.s3.dualstack.eu-west-1.amazonaws.com/arduino/original/3X/2/6/26c84cff782a8528441208dfe19b842612c1cacf.pdf#page=2) · [Pololu #5222 specification](https://www.pololu.com/product/5222#details)

Before assembled operation, confirm the rear-connector B motor model and measure the raw count for a known output-shaft rotation with the drivetrain disengaged. The existing [Motor A calibration sketch](../MotorA_Calibrate/MotorA_Calibrate.ino) uses the same x2 decoding and reports raw counts. On A, 90° should give about 45 counts and one full turn about 180. Use an independent shaft mark for the reference angle.

## Offline square example

Enter these four lines and press **Preview**.

~~~text
4,0
4,4
0,4
0,0
~~~

With the nominal scales and the pen tip at the origin, the 4 × 4 mm square takes 24 planned segments and about 9.5 seconds. The GUI uses paper coordinates relative to the manual zero. The team's earlier CAD kinematics uses absolute assembly coordinates.
## Initial hardware checks

1. Keep the pen clear of the paper and switch off motor drive power while aligning. Set the gap from the inside face of the left front rail support to the front end face of the left crossbar sleeve to the nominal **63.60 mm**. The corresponding rear gap is **49.40 mm**. Align the pen arm parallel to the rails, with the pen pointing toward the front (CAD −Y). After alignment and a complete stop, use **Set manual zero** to store both encoder references. Repeat physical referencing after reset, Stop, or a fault. [CAD zero reference](https://github.com/kliang04/medical-robotics-group2-arduino/blob/1ba3cfcbef8f4c98c5279b39c6d128fc68d71696/Project%20Progress/Manual%20Zero-2026-11-17/manual_zero_top.png)
2. Use the small shaft sign checks with the arm and rack clear. For A enter `+1` if positive shaft feedback moves the crossbar in CAD +Y and `-1` otherwise. For B enter `+1` if positive shaft feedback turns the arm counterclockwise from above and `-1` otherwise. Enter the measured absolute scales in the GUI. Nominal values are 0.18325957 mm/shaft° for A and 1 arm°/shaft° for B. The GUI defaults the scale entries to these geometry values and leaves both signs blank.
3. Verify return and small movements with the mechanism clear. Use one XY test point before sending a series. Lower the pen manually when ready to draw. Lift it manually between separate strokes.
4. Compare the encoder-derived trace with the marks on paper. Tune and measure position error on the assembled mechanism. PID is implemented in the firmware with initial P-only gains (A Kp 6.5, B Kp 6.0). The existing bench tuning uses A ±1°, B ±2° endpoint bands and PWM caps 100 and 50. In this geometry the B tolerance alone is about 1.75 mm near home. Short commands may complete inside that band. Set actual drawing tolerances only after checking installed friction, backlash and feedback.

The initial path envelope is ±5 mm rack travel and ±5° pen-arm angle. Firmware shaft target limits are ±27.29° and ±5°. An encoder-based outer trip (±30° A, ±7° B), encoder checks, and a one-second serial watchdog stop an active move. **Stop** disables the motor outputs and clears pending work. Actual stopping distance and clearance still need hardware checks.

## Bench evidence

The A drive polarity is +1 in the integrated firmware. On 18 November, the earlier −1 setting drove A opposite to a positive target on the same wiring and decoder. The corrected bench build passed a USB idle check. Verify the corrected direction with drive power and the mechanism disengaged. The GUI's A and B signs then map positive encoder readings to the paper axes.

On the same bench, B reported 1,520 counts for an estimated 365° output-shaft turn, consistent with the nominal 1,494 counts per turn. The standalone bench tuner used Kp 7, minimum PWM 40 and maximum PWM 50. For the coordinated firmware, the initial B setting is Kp 6 with a proportional output capped at PWM 50. The assembled mechanism still needs initial movement and trajectory checks. [Group 2 bench handoff](https://github.com/kliang04/medical-robotics-group2-arduino/blob/9f78b8bc644586a7da3ce5df5b758a209fa49828/Bench/2026-11-18/README.md)
## Serial data

115200 baud, newline-delimited ASCII CSV. `HELLO` returns `HELLO,1,120`. `PING` refreshes the link watchdog. The GUI uses `ZERO`, `CLEAR`, `ADD,<shaft A °>,<shaft B °>,<duration ms>`, `RUN`, and `STOP`. The controller acknowledges each command before the GUI sends the next one. Status messages carry state, measured angles and relative counts. `DONE` follows settling at the final waypoint. `FAULT,<reason>` ends the run and requires a new physical reference.

Both axes use a shared segment clock. The host subdivides straight Cartesian legs and checks the complete path before upload. The controller interpolates shaft setpoints between waypoints and uses measured angles for closed-loop feedback.

## Verify without a board

~~~powershell
python -B -m unittest -v test_plotter
~~~

The Python suite covers FK/IK, whole-path bounds and serial flow. The desktop firmware simulation checks encoder conversion, drive outputs, trajectory completion, Stop, link timeout and travel limits. Full UNO R4 linking and motion on the assembled machine are pending.
