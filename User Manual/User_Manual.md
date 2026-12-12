# Pen plotter user manual

中文手册 · [Markdown](User_Manual_zh.md) · [PDF](User_Manual_zh.pdf)

## Machine and wiring

The A carriage moves the pen along paper Y. The B arm swings it along paper X. Lift and lower the pen by hand with the black 12 V motor plug disconnected.

**Disconnect USB and 12 V before changing any wiring.** USB powers the UNO R4 WiFi and both encoders. Connect the 12 V supply positive to L298N VS and negative to GND. Join UNO GND, L298N GND, supply negative and both green encoder leads. Remove the ENA and ENB jumpers for PWM control.

| Connection | A · EMG30 carriage | B · Pololu #5222 arm |
| --- | --- | --- |
| Encoder channels A / B → UNO | Blue → D2, purple → D10 | Yellow → D3, white → D11 |
| Encoder power / return | Brown → UNO 5V, green → GND | Blue → UNO 5V, green → GND |
| Motor leads → L298N | Red → OUT1, black → OUT2 | Red → OUT3, black → OUT4 |
| UNO → L298N direction | D4 → IN1, D5 → IN2 | D7 → IN3, D8 → IN4 |
| UNO → L298N enable (PWM) | D6 → ENA | D9 → ENB |

![Wiring diagram showing the connectors, control pins and two power supplies](../Wiring/wiring-diagram-en.png)

Full-size wiring diagram · [PNG](../Wiring/wiring-diagram-en.png) · [SVG](../Wiring/wiring-diagram-en.svg)

## Start up and calibrate

1. **Prepare the board.** Unplug the black 12 V plug. Lift the pen and check clearance in both directions. Use the lab board already flashed with `BB12D997`. To flash another UNO R4 WiFi, open [PlotterController.ino](../Arduino/PlotterController/PlotterController.ino) in Arduino IDE, select the board and port, upload over USB and close Serial Monitor.
2. **Open the GUI.** Double-click `Plotter_GUI.exe` in `Releases/Item_36_GUI_2026-12-10/`. The built-in default profile (`9478B559189A412E`) lets you preview offline even without a local profile. For source use, install Python 3.10+ with Tkinter, then in `Python/` run `python -m pip install -r requirements.txt` and `python plotter.py`.
3. **Check the USB stop.** Leave 12 V unplugged. Click **Refresh ports**, select the UNO (`COM4` on the lab bench) and click **Connect**. The GUI checks `HELLO,5,120,KEATS2,<uid>,<boot>`. Proceed when `Status` shows `Align both axes at their marks` or `Connected · Run unavailable`, `IDLE` is reported, both PWM outputs are zero, and counts are steady.
4. **Check direction.** From clear mid-travel with the pen raised, keep hands clear and reconnect 12 V. Select `counts` (`2`, `5`, `10` for A; `2`, `5`, `20` for B). Tap one arrow at a time (↑ A+, ↓ A−, → B+, ← B−) and wait for the axis to stop before the next tap. Inward retreat appends ` · retreat 2 counts` (A) or ` · retreat 1 counts` (B).

| Arrow | Positive direction | Opposite arrow |
| --- | --- | --- |
| ↑ A+ | Paper Y+, carriage toward the keyboard | ↓ A− moves away |
| → B+ | Paper X+, arm toward the rack on the right | ← B− moves left |

### Teach the five points once

1. Click **Recalibrate assembly** to expand the 5-step wizard (collapsed by default). Use the single guide button in sequence: **1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply** (with **Cancel** beside it).
2. Each of the four limits opens a confirmation dialog (`Mark A min`, `Mark A max`, `Mark B min`, `Mark B max`) with **Confirm mark** and **Cancel** (canceling the dialog aborts only that mark; **Cancel** on the wizard aborts the whole session and keeps the previous profile).
3. For step 5, align both axes with their neutral marks, place the sheet's origin under the raised tip, click **5/5 Paper zero**, then explicitly click **Save & apply**. The wizard collapses when done.

### Set up the next sheet or session

| Situation | What to do |
| --- | --- |
| First connection on a new PC or same machine/sheet | After the USB stop check, manually align both axes at their neutral marks and click **Reuse at marks** (unplug 12 V before aligning by hand). When the local profile is empty and the board UID matches, this writes and activates the workspace. |
| Fresh sheet, same assembly | Reuse the marks first. Click **Change paper zero**, jog to the new origin with B within ±2 counts of neutral, and click **Set paper zero**. |
| Changed arm, rack engagement or lost marks | Click **Recalibrate assembly** and teach all five points again. |

## Draw, record and recover

| GUI control | What it draws |
| --- | --- |
| **Click white canvas** | Adds points directly in paper coordinates (no numeric input box or fixed `(1,1)` button). Single point = `Exp 1: Canvas point`; multiple points = `Custom polyline`. Use **Undo point** and **Clear points** to edit. |
| **Exp 2: Square 2 mm** | Draws a 2 mm square with paper zero at a corner. |
| **Square side (mm)** | Draws a square with an integer side of 1–40 mm, starting and closing at the midpoint of the first edge. |
| **Mirror X** / **Mirror Y** | Reverses the sign of the selected coordinate. Set the path or size first, then check the mirrored preview. |

1. **Rehearse pen-up.** The preview origin sits at the bottom-center axis intersection, showing the curved paper boundary (built-in profile approx. `X -40.93..+38.10`, `Y -11.00..+83.59 mm`) with positive Y filling the main view. Last-point coordinates and `LINK_WARNING` appear in the diagnostics line; `Status` is a separate single-line phrase (`Ready` / `Ready · Click Run`). Click **Preview**, then **Run** and wait for `DONE` (`Run complete`). The pen-tip marker hides if feedback is ≥350 ms old or unreferenced.
2. **Draw on paper.** Still pen-up, select **Return to zero** and **Run** if a return is needed. Unplug 12 V to lower the pen, clear hands, restore power, reselect the job and mirrors, **Preview**, and **Run**.
3. **Review the result.** Blue shows the plan; orange shows the encoder estimate. Measure the ink trace on the sheet. Each run saves a 30-column CSV under `runs/` beside the active profile. **Export CSV** (`Export run CSV`) saves a copy. Press **STOP**, verify zero drive, unplug 12 V, click **Disconnect**, and use **Replay CSV** (`Open run CSV`) to play back offline.

### Stop and recover

**Press STOP immediately for unexpected motion. If motion continues or the stop is unconfirmed, pull the black 12 V plug immediately.** Keep clear until the machine is still. Unplug 12 V before aligning marks by hand.

| Indication | Action |
| --- | --- |
| Operator **STOP** | Confirm both outputs are zero. Realign both marks, select **Reuse at marks** and preview again. |
| `NO_FEEDBACK` | Unplug 12 V. Check encoder power, plugs and free movement. After correction, confirm STOP, zero outputs and steady counts, then click **Clear fault**. At IDLE, raise the pen, clear hands and restore 12 V. Test the affected axis alone before reuse. |
| `LIMIT` on a command | Check clearance and taught limits. Use an offered inward tap if in the guard zone. Preview a smaller or mirrored path. |
| `COAST` / `REVERSE` | Unplug 12 V. Check for binding, loose parts, cable pull or reversed motor/encoder leads. Correct the cause, press the onboard RESET with 12 V out and repeat the USB and direction checks. |
| `LINK_WARNING` | Unplug 12 V immediately (`Status` shows `STOP unconfirmed · Unplug 12 V`). Check the USB cable and port, then disconnect and reconnect explicitly. Verify IDLE and zero drive. Rebind the marks and rehearse pen-up. |
