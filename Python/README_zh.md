**UNO R3 V4 Reference** · 请使用[四点标定与中位设参考说明](../V4_QUICKSTART.md)。下文仅适用于旧 R4。

# KEATS2 绘图仪软件

[English](README.md)

使用已烧录 `BB12D997` 的主板时，可双击 [Releases/Item_36_GUI_2026-12-10/](../../Releases/Item_36_GUI_2026-12-10/Plotter_GUI.exe) 中的 `Plotter_GUI.exe`（内置默认标定 `9478B559189A412E`，无本地档时亦可离线看图）。从源码启动需有 Python 3.10 或更高版本及 Tkinter，在本目录打开 PowerShell 后运行以下命令。

```powershell
python -m pip install -r requirements.txt
python plotter.py
```

拔下黑色 12 V 电机插头，选择 UNO 端口（实验台为 `COM4`），点 **Connect**，确认 `IDLE` 且两轴 PWM 均为零。抬笔、确认净空后插回 12 V，两轴各选 2 格，逐一点按方向键（↑ A+、↓ A−、→ B+、← B−）。运动异常立即按 **STOP**，无法确认停稳时立即拔下 12 V。

| 用途 | 文件或操作 |
| --- | --- |
| 标定或复用 | 对齐两轴中性刻线后点 **Reuse at marks**（本地档为空且主板 UID 匹配时自动写入并激活工作区）。重新标定时点 **Recalibrate assembly**，依次完成 **1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply**（旁配 **Cancel**）。单独换纸零点 **Change paper zero**（B 须保持在中性刻线 ±2 counts 内）。 |
| 绘图 | 直接点击白色工作区画布加点（单点即 `Exp 1: Canvas point`，多点即 `Custom polyline`），配 **Undo point** 与 **Clear points**；或选 **Exp 2: Square 2 mm** / **Square side (mm)**（1–40 mm）。设置 **Mirror X** / **Mirror Y** 后点 **Preview**、**Run**。需要避免回程落墨时，先抬笔单独运行 **Return to zero**。 |
| 回看数据 | 蓝线是规划轨迹，橙线是编码器估算轨迹。[run_log.py](run_log.py) 将 30 列 CSV 存到当前标定文件旁的 `runs/`。**Export CSV** 另存副本，断开连接后可用 **Replay CSV** 回放。 |
| 查找源码 | [plotter.py](plotter.py) 提供界面，[kinematics.py](kinematics.py) 规划轨迹，[protocol.py](protocol.py) 负责与 UNO 通信。[travel_wizard.py](travel_wizard.py) 处理标定，[travel_profile.py](travel_profile.py) 存取标定数据。 |
| 个人报告的离线逆运动学对比 | 运行 `python compare_ik.py --output results --csv-only`。[分析脚本](compare_ik.py) |
| 自动化测试 | 在本目录（`Python/`）使用 Python 3.12、Tk 和 PATH 中的 g++ 运行 `python -m unittest discover -p "test_*.py"`，通过 [test_suite.py](test_suite.py) 发现并运行 [../Tests](../Tests) 中的全部 8 个测试模块（`196/196`）。 |

