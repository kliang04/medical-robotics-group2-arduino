# Group 2 integration handoff for 18 November 2026

## Bench status

B passed the unloaded single-axis check in the dual-axis firmware. A received a direction correction after its feedback moved opposite to a positive target. The corrected A build compiled and was uploaded to the Arduino UNO R4 WiFi. Its USB-only idle readings were `0.00,0.00`. The powered direction and return-to-zero checks with this build are pending.

### B axis

| Test | Result |
| --- | --- |
| Encoder direction at PWM `80/255` for 500 ms | Positive pulse gave D3/D11 edge counts of 608/607 and a signed count of +608. Negative pulse gave 481/481 and a signed count of −481. |
| Output shaft scale | 1,520 counts for a visually estimated 365° gives roughly 1,499 counts per output revolution. The firmware uses the nominal 1,494 counts per revolution with D3 change interrupts and D11 for direction. |
| Single-axis position tuning | With `Kp=7`, minimum PWM `40` and maximum PWM `50`, both repeat runs used the same zero reference. Each run completed two `+5` moves and returned to +1.93°, within the ±2° bench tolerance. |
| Dual-axis firmware, B only | `0,5` settled at `0.00,3.37` (B error 1.63°). The following `0,0` settled at `0.00,1.93` (B error 1.93°). The inspected A readings stayed at 0.00°. |

The B parameters are the starting point for unloaded bench checks. The return result had about 0.07° of margin at the ±2° threshold.

### A axis

The encoder uses D2/D10. Handling the A encoder supply and ground leads caused intermittent jumps. One USB-only check after fixing the connections and reconnecting USB returned 101 consecutive `0.00,0.00` readings over about five seconds. In the following powered `5,0` attempt, A stayed at 0.00° and B stayed at its pre-command reading of −0.72°. The same attempt recorded no feedback movement and the operator could not tell whether the shaft moved.

In a subsequent manual test, `5,0` produced no visible A movement. After a stop/reset command, `10,0` visibly moved A and settled at `-14.00,0.00`, opposite the desired A feedback direction with the old `motorSign=-1`. The updated sketch uses `motorSign=+1` for A, with `Kp=6.5`, minimum PWM `0`, maximum PWM `100` and a ±1° position tolerance. B uses `motorSign=-1` and its measured bench settings above.

## Arduino sketches and serial interface

- [DualAxisPID.ino](../../DualAxisPID/DualAxisPID.ino) is the two-axis firmware. Target board is Arduino UNO R4 WiFi.
- [B_Encoder_Test.ino](../../B_Encoder_Test/B_Encoder_Test.ino) is the B-only 80/255, 500 ms encoder check. Send `g` at 115200 baud and read D3/D11 edge counts and signed net count.
- [B_Position_Tuner.ino](../../B_Position_Tuner/B_Position_Tuner.ino) is the B-only tuning sketch. At 115200 baud with New Line, use `Z` to set zero, `F` for target +10°, `+5` to add 5° to the measured angle, `R` for return to zero and `S` to stop. Set `kp 7`, `max 50` and `min 40` to reproduce the bench settings.

For `DualAxisPID`, select **115200 baud and New Line**. Send one `A_target,B_target` pair and read the continuous `A_actual,B_actual` stream. All four values are motor output shaft angles in degrees. Readings arrive approximately every 50 ms. Lowercase `s` stops both motors and clears a fault. Lowercase `z` sets the stationary shaft positions as a new zero. Uploading the sketch establishes a new reference from the positions at startup.

## Week 5–7 and next bench check

- **Week 5** covers forward kinematics, reachable workspace and the Arduino serial interface. The software exercises ran beforehand. Use the board angle pairs as Python input after agreeing on physical zero, positive directions, units and the conversion from motor angles to slide displacement `s` and pen-arm angle `θ`.
- **Week 6** covers analytical inverse kinematics and pen-tip paths. The IK→FK round trip and conversion of simulated controller feedback to pen-tip coordinates have been checked offline. A measured two-axis path is pending.
- **Week 7** covers Jacobian and differential IK, damped least squares, Jacobian transpose and SVD manipulability. MATLAB checks and simulated integration already ran. The live motion test still depends on reliable A/B feedback and physical reference calibration.

The next live step is to keep the mechanism disengaged, check USB-only idle feedback, then try `10,0` under observation with the corrected build. Verify that A's angle increases and settles in 9°–11°, with B stable near zero. Then command `0,0` from the same zero reference and check A settles within ±1°. Only after both single-axis checks pass should the group run a small simultaneous command and pass the two-column feedback trace to the Python workspace and trajectory code.

## Recorded evidence

- B encoder direction under short pulses — [b-axis-reverse-80-500ms-2026-11-18.json](b-axis-reverse-80-500ms-2026-11-18.json) and [b-axis-reverse-80-500ms-2026-11-18.csv](b-axis-reverse-80-500ms-2026-11-18.csv).
- B output shaft scale — [b-axis-horizontal-turn-2026-11-18.json](b-axis-horizontal-turn-2026-11-18.json) and [b-axis-horizontal-turn-2026-11-18.csv](b-axis-horizontal-turn-2026-11-18.csv).
- A retest at `5,0` after USB reconnection — [a-axis-usb-fix-5deg-retest-2026-11-18.csv](a-axis-usb-fix-5deg-retest-2026-11-18.csv).
- The later B position tests and the old-direction A `10,0` result are observations from the Arduino IDE Serial Monitor recorded in this handoff.

## Run the offline code

Open the MATLAB folder and run `verify_week7`, `lab73_manipulability` or `demo_dls_pid` with the helper functions beside them. The demo uses a simulated serial exchange and writes its results in the current MATLAB directory. [MATLAB scripts](../../MATLAB)

The Python module provides forward and inverse kinematics for the slide and rotating pen arm and uses the Python standard library. Its motor-angle conversion uses CAD assumptions for simulation. Confirm those signs and scales against the assembled mechanism before commanding it. [Group 2 Python kinematics](../../Python/group2_kinematics.py)
