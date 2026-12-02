# V4.1 Dual-Axis Pen Plotter · Group 2

An Arduino UNO R4 WiFi controls the EMG30 rack and the Pololu #5222 pen arm through an L298N. The Python GUI plans paths in millimetres, converts them to shaft-angle targets and displays the encoder trace.

| File | Purpose |
| --- | --- |
| [Arduino sketch](Arduino/PlotterController/PlotterController.ino) | Dual-axis position control, encoder feedback and travel limits |
| [Python GUI](Python/plotter.py) | Offline path preview and serial control |
| [English wiring diagram](Wiring/wiring-diagram-en.svg) | Motor, encoder and L298N pin assignments |

## Run the Python GUI

With Python 3.10 or newer and Tkinter, run these commands from the repository root.

~~~powershell
python -m pip install -r Python/requirements.txt
python Python/plotter.py
~~~

Select **Preview** to run the example with the Arduino disconnected. Enter one `X,Y` pair in millimetres per line.

## Breadboard power

| Rail | Connections |
| --- | --- |
| 5 V | UNO 5V, EMG30 brown and Pololu blue |
| GND | UNO GND, L298N GND and both green encoder leads |

The external 12 V supply and both motor outputs connect directly to the L298N. Check continuity across any split breadboard rails. With the 12 V supply off and the UNO on USB, verify about 5 V between the Pololu blue and green wires at the motor connector.

## Hardware commissioning

This matched Arduino and Python version passes the UNO R4 WiFi build and the offline GUI preview. The bare rack passed end-stop and reverse retreat checks with the bench firmware. Both B directions and encoder feedback still need to be verified after connecting the breadboard supply. The formal B drive polarity, installed pen clearance and powered drawing remain to be validated.

After verifying each axis separately, use the Arduino IDE with **Arduino UNO R4 WiFi** and the sketch above. Close Serial Monitor before connecting from Python. For powered drawing, use **Register rack** with a repeatable physical reference and measured pen-safe stops. Verify clearance for the entire pen arm, its return to park and motor coast. Establish the paper origin with **Set manual zero** after both axes settle.
