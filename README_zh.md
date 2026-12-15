# 第二组绘图机器人 · V5

[下载 V5.1 Final](https://github.com/kliang04/medical-robotics-group2-arduino/releases/tag/v5.1-final) · 可选独立 Windows 程序或含源码与固件的完整 ZIP。界面实时显示 A 轴位移和 B 轴相对中位角度。

当前使用 Arduino UNO R3 和 50 mm 笔臂。请先阅读 [V5 上机与四点标定说明](V5_QUICKSTART.md)。

- [主控固件](Arduino/PlotterV5/PlotterV5.ino) 和 [控制器](Arduino/PlotterV5/Controller.h)
- [Python 界面](Python/plotter.py) 和 [画布](Python/canvas_v5.py)
- [运动学](Python/kinematics.py) 和 [串口协议](Python/protocol.py)
- [V5 仿真测试](Tests/test_v5.py)

安装带 Tk 的 Python 3.12 后，在仓库根目录依次运行 `python -m pip install -r Python/requirements.txt` 和 `python Python/plotter.py`。可离线预览。实机运行前请抬笔并核对四个端点，程序会直接移到起画点，不会自动抬笔。

旧版固件、手册和接线图见 [V4.3 归档](https://github.com/kliang04/medical-robotics-group2-arduino/tree/v4.3-gui)。
