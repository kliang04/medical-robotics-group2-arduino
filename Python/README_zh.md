# KEATS2 绘图仪软件

[English](README.md)

使用已烧录 `BB12D997` 的主板时，可双击 V4.2 Y+ Windows 成品包中的 `Plotter_GUI.exe`。从源码启动需有 Python 3.10 或更高版本及 Tkinter，在本目录打开 PowerShell 后运行以下命令。

```powershell
python -m pip install -r requirements.txt
python plotter.py
```

拔下黑色 12 V 电机插头，选择 UNO 端口（实验台为 `COM4`），点 **Connect**，确认 `IDLE` 且两轴 PWM 均为零。抬笔、确认净空后插回 12 V，两轴各选 2 格，逐一点按方向键（↑ A+、↓ A−、→ B+、← B−）。运动异常立即按 **STOP**，无法确认停稳时立即拔下 12 V。

| 用途 | 文件或操作 |
| --- | --- |
| 标定或复用 | 记录四个安全边界和纸面零点，若 **Save and apply** 可用则点击。以后开机对齐两轴刻线，点 **Reuse at marks**。 |
| 绘图 | 选择 (1,1) mm 点、预设 2 mm 方形，或在 **Square side (mm)** 选 1–40 mm。设置镜像后点 **Preview**、**Run**。需要避免回程落墨时，先抬笔单独运行 **Return to zero**。 |
| 回看数据 | 蓝线是规划轨迹，橙线是编码器估算轨迹。[run_log.py](run_log.py) 将 30 列 CSV 存到当前标定文件旁的 `runs/`。**Export CSV** 另存副本，断开连接后可用 **Replay CSV** 回放。 |
| 查找源码 | [plotter.py](plotter.py) 提供界面，[kinematics.py](kinematics.py) 规划轨迹，[protocol.py](protocol.py) 负责与 UNO 通信。[travel_wizard.py](travel_wizard.py) 处理标定，[travel_profile.py](travel_profile.py) 存取标定数据。 |
| 个人报告的离线逆运动学对比 | 运行 `python compare_ik.py --output results --csv-only`。[分析脚本](compare_ik.py) |
| 自动化测试 | `test_*.py` 覆盖软件与模拟器。在开发树的 `Plotter` 目录使用 Python 3.12、Tk 和 PATH 中的 g++，运行 `python -m unittest discover -p "test_*.py"`。 |

开发树另含 S1 维护测试（`test_commissioning_*.py`）。
