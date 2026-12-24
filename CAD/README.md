# Group 2 drawing robot · V4 final CAD

Open the **[complete plotter assembly](Assembly/V4_Plotter.step)** in a STEP viewer to inspect the design at its reference pose. The [pen holder subassembly](Assembly/V4_Pen_Holder.step) shows the fit between the 50 mm arm and the 8° locking wedge. All dimensions are in millimetres.

![V4 C-frame plotter with the rack, drive gear, 50 mm pen arm and locking wedge visible](Assembly/V4_Plotter.png)

## Design files

The assembly contains 19 solids. The first eleven rows below account for 14 of them, including the four rail pins. The remaining five solids represent the two motors and the reference pen. The external electronics tray is supplied separately.

| Component | Quantity | CAD | Mesh |
| --- | ---: | --- | --- |
| C-frame deck | 1 | [STEP](STEP/C_Deck_165mm.step) | [STL](STL/C_Deck_165mm.stl) |
| Motor stand | 1 | [STEP](STEP/Motor_Stand.step) | [STL](STL/Motor_Stand.stl) |
| Right leg support | 1 | [STEP](STEP/Right_Legs.step) | [STL](STL/Right_Legs.stl) |
| Top bar with 28-tooth rack | 1 | [STEP](STEP/Top_Bar_28T_Rack.step) | [STL](STL/Top_Bar_28T_Rack.stl) |
| Sliding Motor Retaining Cap | 1 | [STEP](STEP/Sliding_Motor_Retaining_Cap.step) | [STL](STL/Sliding_Motor_Retaining_Cap.stl) |
| Drive-side rail, 165 mm | 1 | [STEP](STEP/Drive_Rail_165mm.step) | [STL](STL/Drive_Rail_165mm.stl) |
| Free-side rail, 165 mm | 1 | [STEP](STEP/Free_Rail_165mm.step) | [STL](STL/Free_Rail_165mm.stl) |
| Pen arm, 50 mm shaft-to-pen spacing, fit F | 1 | [STEP](STEP/Pen_Arm_50mm_F.step) | [STL](STL/Pen_Arm_50mm_F.stl) |
| Pen locking wedge | 1 | [STEP](STEP/Pen_Wedge_8deg.step) | [STL](STL/Pen_Wedge_8deg.stl) |
| 14-tooth pinion | 1 | [STEP](STEP/Pinion_14T.step) | [STL](STL/Pinion_14T.stl) |
| Rail pin | 4 | [STEP, set of four](STEP/Rail_Pins_x4.step) | [STL, one pin](STL/Rail_Pin.stl) |
| External two-tier electronics tray, R12 | 1 | [STEP](Electronics/Two_Tier_Tray_R12.step) | [STL](Electronics/Two_Tier_Tray_R12.stl) |

## Revision and use

- **V4** is the demonstration and report name. The original CAD identifier is `V5_R13_15_6_L50_F_Assembly`. It identifies the R13 C-frame, 8.08 × 8.00 mm rail sections and revision 15.6 of the pen arm.
- **Assembly references** include the EMG30, [Pololu #5222](https://www.pololu.com/product/5222/resources) and a UB-150 pen envelope. Their geometry shows the mounting relationships. The preview shows the mechanism without the external tray.
- **Fabrication** — Import STL meshes in millimetres. Part orientations can differ from their positions in the assembly. The files describe nominal geometry. Check shaft fits and clearances on the actual hardware before use.
- **Software** — [V4 Reference firmware and GUI](https://github.com/kliang04/medical-robotics-group2-arduino/tree/e4c934201e7adc27a8c8ffac9eb4f57b0307aa13) · [Setup and calibration](../V4_QUICKSTART.md).
- **File integrity** — [SHA-256 checksums](SHA256SUMS.txt) cover all STEP and STL files and the assembly preview.
