# 7MRI0060 · V5 · Arduino UNO R3 · 双轴最小位原点

## 上机三步

1. UNO R3 需要本包 Arduino/PlotterV5/PlotterV5.ino 与同目录 Controller.h，旧底中版固件不兼容。从仓库根目录运行 python Python/plotter.py，选 COM 点 Connect，等待 115200 串口复位握手。抬笔，先短按确认方向，再用 A±、B± 点动到已知安全起点 (A_min, B_min)。按住连续，松手停。禁止手推。设零前无法判断绝对位置，目视留出余量，不要把电机开到机械止挡。
2. 点 Set Origin & Start，当前位置为 (0,0)。点 Square test (40 mm) 直接预览固定方形，或在画布选点后点 Preview。确认后点 Run 开画。默认 View 90° 下 A+ 向右，B+ 向下。画布和方形从当前笔尖位置直接移到首点，不自动回零。蓝色虚线为移笔段，遇凹弧时沿关节插值进场。已在首点容差内则直接画实线。离线预览假定从原点开始。程序不会自动抬笔或在起画点暂停。Rotate 90° 仅顺时针旋转显示，不改变电机方向。越界时修改路径即可。紧急时点 STOP，停稳后重新对齐设零。
3. 抬笔，点 Return to Origin，电机会立即沿两轴各自的回程向最小位移动。等 Run complete 或 Already at target 并核对实际位置，再断电。回程使用编码器，没有自动寻找机械止挡。

## 四点标定

- 首次运行请先核对装配基准和可用行程。需要调整时点 Recalibrate assembly，依次点动至各安全端点，按对应的 Set A−、Set A+、Set B− 或 Set B+。顺序不限，重复点击会覆盖该项，最后点 Save & apply。记录的是留好制动距离的安全工作端点，软件不会再次内缩。
- 软件取 A− 时的 A 读数和 B− 时的 B 读数组成原点。保存时保持当前位置，抬笔点 Return to Origin 即可回到起点。下次开机点动到同一位置再设零。
- 新标定文件为 %LOCALAPPDATA%\7MRI0060\Plotter\travel-profile.v5-min.json。旧底中版文件独立保留。板子 UID 不参与标定匹配。
- 本版按轴心到笔尖中心距 55.0 mm 计算。B 轴允许标定总跨度上限为 700 格，例如 −286 到 +286 保存为 0…572。上限不代表实机安全行程。超过 456 格需使用本包新版固件，旧版会拒绝保存。跨度变大时可画方形尺寸会变化，请以预览为准。
- B 的两端应相对摆臂机械中位对称。默认 A 0…213 格，B 0…426 格，B 从约 −51.33° 旋到 +51.33°。默认行程按传动参数估计，轴向可规划 78 mm 线段，仍须实测。摆臂从左侧横梁向右伸出，工作区两条弧线均向右凸。55.0 mm 笔臂在默认端点间的理论横向跨度为 85.88 mm，默认全宽纸框内从 (0, 20.63) mm 附近起画的最大整数边长方形为 57 mm，实际以预览为准。
- 对越过端点的编码器读数允许 A 1 格、B 2 格抖动，指令目标仍严格受限。超出容差时用允许的方向点动退回。
- 本包不会自动烧录。Tests/PlotterController 仅供旧 R4 回归测试。

## Quick start

1. Use the matching PlotterV5 firmware on the UNO R3. From the repository root run python Python/plotter.py, select the port and Connect. After reset lift the pen and jog to the safe minimum of each axis. Never push either axis by hand or drive into a mechanical stop.
2. Select Set Origin & Start. Select Square test (40 mm) for an immediate preview, or click canvas points and Preview. Press Run to draw. In the default 90° view A+ moves right and B+ moves down. Canvas and square paths start at the current tip without returning home. Dashed travel uses joint interpolation if the straight approach crosses the crescent boundary. Drawing begins immediately when already within tolerance. Offline preview assumes the origin. There is no automatic pen lift or pause at the first corner. Rotate 90° turns only the view clockwise. After STOP, align and set the origin again.
3. Lift the pen before Return to Origin. Verify both axes have stopped at the minima before powering down.

Recalibrate assembly records four safe endpoints in any order. Press the corresponding Set button again to replace a reading. Teach B limits symmetrically about mechanical neutral. Save & apply combines the two minimum readings into the origin. Verify the nominal 78 mm travel on the machine.

This version uses a 55.0 mm pen arm. The maximum B calibration span is 700 counts. Spans over 456 require the updated firmware included here. Use measured safe endpoints and preview each path.

## Tests

Use Python 3.12 with Tk, pyserial 3.5 and a C++17 compiler (g++ or CXX set to its full path). From Python run python -m unittest test_suite. From the package root compile with arduino-cli compile --fqbn arduino:avr:uno Arduino/PlotterV5.
