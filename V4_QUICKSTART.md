# Plotter V4 Reference · 50 mm · UNO R3

Run `python Python/plotter.py` from the repository root. Flash the matching `Arduino/PlotterV5` sketch to the UNO R3.
No automatic flashing or homing is performed. Connect waits 300 ms after opening the port and clears buffered input once before starting the handshake. A failed flush closes the port. Frame validation remains unchanged.

## First use or changed hardware

1. Lift the pen, check clearance and connect. Jog with A± / B± only. Never push the axes or drive into a mechanical stop.
2. Select **Recalibrate assembly** and record all four safe working limits in any order. Leave room to stop. Teach B− and B+ symmetrically about the perpendicular +Y arm position. Set B centre during calibration changes only the temporary display.
3. Select **Save & apply**. Check the measured travel and physical alignment before running. The saved file is %LOCALAPPDATA%/7MRI0060/Plotter/travel-profile.v5-min.json. Board identity cannot verify that the assembly is unchanged.

## Daily use with measured limits

1. Lift the pen. Jog A to the A− reference mark. Jog B perpendicular to the crossbar into the workspace (+Y). In the default rotated view +Y points right.
2. Choose **Set Reference (A− / B Centre)**. Check the illustrated pose and saved spans. Cancel if uncertain. Confirm sends only CFG CENTER and leaves both motors off. Expect A 0.00 mm and B near 0°. The machine cannot sense the physical alignment.
3. Preview the path. Run moves directly to its first point and draws without pausing or lifting the pen. The dashed approach is travel. **Return to Origin (A− / B−)** moves immediately to both taught minima. Lift the pen first. This is a separate move away from B centre.

The matching firmware advertises KEATS2V5CENTER. Upgrade older firmware (including KEATS2V5MIN) before setting a reference. Set Reference remains disabled until the matching firmware and measured travel are available.

STOP clears the reference. After a fault inspect the cause, reconnect as prompted, then align and confirm again. No cached reference is restored after STOP, reconnect or reset. The UNO boot identifier cannot reliably distinguish restarts.

## 使用说明

- 首次使用、硬件变化、端点不对称或无法确认标定来源时，先抬笔，用 GUI 点动，在 Recalibrate assembly 中记录四个安全端点，顺序不限。B 两端应相对机械中位对称。不要手推或撞机械止挡。Save & apply 后核对实际行程。
- 日常抬笔，将 A 对准 A− 标记，B 臂垂直横梁，朝工作区 +Y。点击 Set Reference，核对示意图与跨度再确认。确认不会运动。A 显示 0 mm，B 约 0°。软件无法判断实物是否摆正。
- 旧固件（包括 KEATS2V5MIN）会提示升级，Set Reference 保持禁用。请先升级至 KEATS2V5CENTER 并核对标定。Return to Origin 会立即向 A−、B− 运动，请先抬笔。STOP 后重新对齐设参考。故障请先排查，再重连设参考。
- 原版曾把默认 A 213、B 426 格保存到磁盘。遇到这对数值且没有新版四端记录标识时，Set Reference 会禁用，需要重新标定一次。其他旧版非默认跨度沿用已校验的标定文件，仍须人工确认适用于当前装配。
- 图示和测试数据来自模拟器，不代表实际机器。未改变 PID、运动学、50 mm 笔臂或 A− / B− 坐标原点。

## Reference calculation and compatibility

A anchor equals raw A. B anchor equals (raw B − floor(saved B span / 2)) modulo 2^32. The display retains the true half span, so odd spans read −0.12° at confirmation. The host checks the saved profile, snapshot, ACK payload and READY state. The firmware checks the epoch, both positions and travel ranges. Neither endpoint can verify mechanical alignment without the operator.

Prior GUIs could save the 213 / 426 estimate. Those exact spans require a fresh four-mark record unless already tagged by this release. Valid non-default minimum-origin profiles are accepted as previously measured. Verify that the hardware and spans match. The default limits are for preview only. The B span ceiling is 700 counts and does not establish safe physical travel.

## Tests

Use Python 3.12 with Tk, pyserial 3.5 and a C++17 compiler (g++ or CXX set to its full path). From Python run python -m unittest test_suite. From the package root compile with arduino-cli compile --fqbn arduino:avr:uno Arduino/PlotterV5.

## V4 arm angle and coordinates

Measure θ counterclockwise from +X. When the arm points along +Y, θ is 90° and the GUI reads 0°. A positive B jog reduces θ. The GUI continues to show clockwise displacement β from centre, so θ = 90° − β. The internal trigonometric functions take radians.

For a bar at X = 40 mm, a 50 mm arm and bar travel d from A−, the tip lies at X = 40 + r cos θ and Y = d + r sin θ. The reference for Y is the pivot at d = 0. The value 40 is a translation for the diagram, not a calibration constant.

The GUI uses the starting tip as its origin. Subtract (40 + r cos θ₀, r sin θ₀) to obtain (x, y). At B−, θ₀ is 90° plus half the taught angular span. For example, with θ₀ = 150°, θ = 60° and d = 20 mm, the same tip has coordinates (65.0, 63.3) mm in the diagram and (68.3, 38.3) mm on the GUI.

The planner solves θ = acos(x/r + cos θ₀) and d = y − r(sin θ − sin θ₀) on the upper semicircle. Both joint limits still apply. For (d, θ) in mm and radians, the Jacobian rows are [0, −r sin θ] and [1, r cos θ]. Its determinant r sin θ vanishes at 0° and 180°. The offline damped least-squares comparison scales the angular column by 1/r for arc length.

## V4 角度与坐标

讲义角 θ 从 +X 逆时针量起。GUI 显示从中位顺时针量的 β，因此 θ = 90° − β。B+ 时 θ 变小。两轴最小位的笔尖仍是 GUI 原点，示意图的 40 mm 偏移会在坐标相减时抵消。原有标定、控制器和电机指令单位保持不变。
