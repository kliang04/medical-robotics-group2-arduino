# V4 Final · 50 mm · Arduino UNO R3

On Windows, extract the full ZIP and run **Plotter_GUI_V4_50mm.exe**. Only the files in Arduino/PlotterV5 are for the UNO R3. The Tests folder includes simulator fixtures. The compiled HEX is for the same sketch.

A shows travel from A− in millimetres. B shows the angle relative to its centre in degrees. During calibration, align the arm to mechanical neutral before selecting **Set B centre**. This button sets a display reference only. Saving uses the midpoint of the two B limits. Check both limits on the assembled machine before moving. There is no fixed ±70° software limit.

Windows 用户请解压完整 ZIP 后运行 **Plotter_GUI_V4_50mm.exe**。UNO R3 使用 Arduino/PlotterV5 下的固件。Tests 仅用于离线测试。

A 显示距 A− 的位移，单位为毫米。B 显示相对中位的角度。标定时先对准机械中位，再点 **Set B centre** 设置临时显示参考。保存后按两个 B 端点的中点计算。实际运行前请核对两端余量，程序没有固定的 ±70° 限位。

# 7MRI0060 · V4 Final · Arduino UNO R3 · 双轴最小位原点

## 上机三步

1. UNO R3 需要本包 Arduino/PlotterV5/PlotterV5.ino 与同目录 Controller.h，旧底中版固件不兼容。50 mm 笔臂打开 Plotter_GUI_V4_50mm.exe，选 COM 点 Connect，等待 115200 串口复位握手。抬笔，先短按确认方向，再用 A±、B± 点动到已知安全起点 (A_min, B_min)。按住连续，松手停。禁止手推。设零前无法判断绝对位置，目视留出余量，不要把电机开到机械止挡。
2. 点 Set Origin & Start，当前位置为 (0,0)。点 Square test (40 mm) 直接预览固定方形，或在画布选点后点 Preview。确认后点 Run 开画。默认 View 90° 下 A+ 向右，B+ 向下。画布和方形从当前笔尖位置直接移到首点，不自动回零。蓝色虚线为移笔段，遇凹弧时沿关节插值进场。已在首点容差内则直接画实线。离线预览假定从原点开始。程序不会自动抬笔或在起画点暂停。Rotate 90° 仅顺时针旋转显示，不改变电机方向。越界时修改路径即可。紧急时点 STOP，停稳后重新对齐设零。
3. 抬笔，点 Return to Origin，电机会立即沿两轴各自的回程向最小位移动。等 Run complete 或 Already at target 并核对实际位置，再断电。回程使用编码器，没有自动寻找机械止挡。

## 四点标定

- 首次运行请先核对装配基准和可用行程。需要调整时点 Recalibrate assembly，依次点动至各安全端点，按对应的 Set A−、Set A+、Set B− 或 Set B+。顺序不限，重复点击会覆盖该项，最后点 Save & apply。记录的是留好制动距离的安全工作端点，软件不会再次内缩。
- 软件取 A− 时的 A 读数和 B− 时的 B 读数组成原点。保存时保持当前位置，抬笔点 Return to Origin 即可回到起点。下次开机点动到同一位置再设零。
- 新标定文件为 %LOCALAPPDATA%\7MRI0060\Plotter\travel-profile.v5-min.json。旧底中版文件独立保留。板子 UID 不参与标定匹配。
- 本版按轴心到笔尖中心距 50.0 mm 计算。B 轴允许标定总跨度上限为 700 格，例如 −286 到 +286 保存为 0…572。上限不代表实机安全行程。超过 456 格需使用本包新版固件，旧版会拒绝保存。跨度变大时可画方形尺寸会变化，请以预览为准。
- B 的两端应相对摆臂机械中位对称。默认 A 0…213 格，B 0…426 格，B 从约 −51.33° 旋到 +51.33°。默认行程按传动参数估计，轴向可规划 78 mm 线段，仍须实测。摆臂从左侧横梁向右伸出，工作区两条弧线均向右凸。50.0 mm 笔臂在默认端点间的理论横向跨度为 78.07 mm，默认全宽纸框内从 (0, 18.76) mm 附近起画的最大整数边长方形为 59 mm，实际以预览为准。
- 对越过端点的编码器读数允许 A 1 格、B 2 格抖动，指令目标仍严格受限。超出容差时用允许的方向点动退回。
- 本包不会自动烧录。Tests/PlotterController 仅供旧 R4 回归测试。

## Quick start

1. Use the matching PlotterV5 firmware on the UNO R3. For the 50 mm arm open Plotter_GUI_V4_50mm.exe, select the port and Connect. After reset lift the pen and jog to the safe minimum of each axis. Never push either axis by hand or drive into a mechanical stop.
2. Select Set Origin & Start. Select Square test (40 mm) for an immediate preview, or click canvas points and Preview. Press Run to draw. In the default 90° view A+ moves right and B+ moves down. Canvas and square paths start at the current tip without returning home. Dashed travel uses joint interpolation if the straight approach crosses the crescent boundary. Drawing begins immediately when already within tolerance. Offline preview assumes the origin. There is no automatic pen lift or pause at the first corner. Rotate 90° turns only the view clockwise. After STOP, align and set the origin again.
3. Lift the pen before Return to Origin. Verify both axes have stopped at the minima before powering down.

Recalibrate assembly records four safe endpoints in any order. Press the corresponding Set button again to replace a reading. Teach B limits symmetrically about mechanical neutral. Save & apply combines the two minimum readings into the origin. Verify the nominal 78 mm travel on the machine.

With the 50.0 mm pen arm and default limits, the lateral span is 78.07 mm. The 40 mm test square starts at the lower edge of the full-width rectangle, near (0, 18.76) mm. The maximum whole-mm square there is 59 mm. The maximum B calibration span is 700 counts. Spans over 456 require the updated firmware included here. Use measured safe endpoints and preview each path.

## Tests

Use Python 3.12 with Tk, pyserial 3.5 and a C++17 compiler (g++ or CXX set to its full path). From Python run python -m unittest test_suite. From the package root compile with arduino-cli compile --fqbn arduino:avr:uno Arduino/PlotterV5.

## V4 arm angle and coordinates

Measure θ counterclockwise from +X. When the arm points along +Y, θ is 90° and the GUI reads 0°. A positive B jog reduces θ. The GUI continues to show clockwise displacement β from centre, so θ = 90° − β. The internal trigonometric functions take radians.

For a bar at X = 40 mm, a 50 mm arm and bar travel d from A−, the tip lies at X = 40 + r cos θ and Y = d + r sin θ. The reference for Y is the pivot at d = 0. The value 40 is a translation for the diagram, not a calibration constant.

The GUI uses the starting tip as its origin. Subtract (40 + r cos θ₀, r sin θ₀) to obtain (x, y). At B−, θ₀ is 90° plus half the taught angular span. For example, with θ₀ = 150°, θ = 60° and d = 20 mm, the same tip has coordinates (65.0, 63.3) mm in the diagram and (68.3, 38.3) mm on the GUI.

The planner solves θ = acos(x/r + cos θ₀) and d = y − r(sin θ − sin θ₀) on the upper semicircle. Both joint limits still apply. For (d, θ) in mm and radians, the Jacobian rows are [0, −r sin θ] and [1, r cos θ]. Its determinant r sin θ vanishes at 0° and 180°. The offline damped least-squares comparison scales the angular column by 1/r for arc length.

## V4 角度与坐标

讲义角 θ 从 +X 逆时针量起。GUI 显示从中位顺时针量的 β，因此 θ = 90° − β。B+ 时 θ 变小。两轴最小位的笔尖仍是 GUI 原点，示意图的 40 mm 偏移会在坐标相减时抵消。原有标定、控制器和电机指令单位保持不变。
