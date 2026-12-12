# 第 2 组双轴绘图仪

[English](README.md) · [中文手册（PDF）](<User Manual/User_Manual_zh.pdf>) · [中文手册（Markdown）](<User Manual/User_Manual_zh.md>)

A 轴带动滑架沿纸面上下移动（Y），B 轴带动笔臂左右摆动（X）。USB 为 UNO R4 WiFi 和编码器供电，黑色 12 V 插头经 L298N 为电机供电，两路电源共地。[接线图（PNG）](Wiring/wiring-diagram-en.png) · [矢量接线图](Wiring/wiring-diagram-en.svg)

## 快速上手

1. 拔下黑色 12 V 插头，抬起笔尖。可直接使用已烧录 `BB12D997` 的主板。如需烧录，在 Arduino IDE 打开 [PlotterController 主程序](Arduino/PlotterController/PlotterController.ino)，选择 **Arduino UNO R4 WiFi**，通过 USB 上传。
2. 双击 [Releases/Item_36_GUI_2026-12-10/](../Releases/Item_36_GUI_2026-12-10/Plotter_GUI.exe) 中的 `Plotter_GUI.exe`。从源码启动则在 [Python 目录](Python/README_zh.md)运行 `python plotter.py`。
3. 保持 12 V 断开，选择 UNO 端口（实验台为 `COM4`），点 **Connect**。确认 `Status`、`IDLE` 且两轴 PWM 均为零。手离开机构后插回 12 V，两轴各选 2 格，依次点按 ↑ A+、↓ A−、→ B+、← B− 核对方向。
4. 首次连接新电脑（或本地档为空且主板 UID 匹配）时，对齐两轴中性刻线后点 **Reuse at marks** 写入并激活工作区；或点 **Recalibrate assembly** 按五步向导（**1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply**）重新标定。点击白色画布选点，点 **Preview**，再抬笔点 **Run** 试走。运动异常立即按 **STOP**；若出现 `STOP unconfirmed · Unplug 12 V`，立即拔下 12 V。

| 想做什么 | 入口 |
| --- | --- |
| 绘图、查看记录 | [中文手册](<User Manual/User_Manual_zh.pdf>)介绍画布选点/折线、**Exp 2: Square 2 mm**、自选 1–40 mm 方形、镜像、回零及 CSV 回放。 |
| 个人报告的离线逆运动学对比 | 运行 [Python/compare_ik.py](Python/compare_ik.py)。 |
| 自动化测试或查找模块 | 在 `Python/` 运行 `python -m unittest discover -p "test_*.py"` 即跑全套 D 套件（196/196，测试位于 [Tests](Tests)），见 [Python 文件分工及测试命令](Python/README_zh.md)。 |
