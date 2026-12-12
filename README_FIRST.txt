7MRI0060 Applied Medical Robotics — Group 2 Plotter (V4.3 GUI + Built-in Calibration Bundle)
===========================================================================================

Verified Firmware: BB12D997976CF3F3689CBDB68D062177236FE517D4AEFBBBA0CE232F96F21929 (85,208 B)
Protocol Handshake: HELLO,5,120,KEATS2
Coordinate Sign: A+ = Y+ (up), A- = Y- (down), B+ = X+ (right), B- = X- (left), Fixed PEN
Built-in Default Profile: 9478B559189A412E (bounds [-42,181,-256,221], guards [12,11,13,15], zero [0,0])

What's New in V4.3:
- Built-in default calibration (`default-travel-profile.json`): works offline on any new PC and
  initializes %LOCALAPPDATA%\7MRI0060\Plotter\travel-profile.y-plus.json on first `Reuse at marks`
  when board UID matches.
- Dedicated single-line Status display + sequential 5-step teaching wizard (`1/5 A-`..`5/5 Paper zero` -> `Save & apply`).
- Click-to-plot white canvas (replaces fixed (1,1) button; supports Exp 1 single point & multi-point polylines,
  `Undo point` / `Clear points`, bottom-mid Y=0 workspace view).

Contents:
1. Plotter_GUI.exe (11,511,896 B, SHA-256 bc35d7e2e98009aa1d84f006713c2c96cb58c6a9cc4abfc8b363758b8507a6bc)
2. Arduino\PlotterController\ (UNO R4 WiFi sketch) & Firmware_BIN\ (BB12D997...)
3. Python\ (application + default-travel-profile.json + bilingual READMEs + test_suite.py) & Tests\ (full D suite)
4. User Manual\ (updated 3-page EN & ZH PDFs + MD), Wiring\, Station_Data\ (9478B559189A412E + 40 mm DONE CSVs)
