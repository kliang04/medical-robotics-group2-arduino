# 第二组绘图机器人 · V4 Reference

请配套使用同一次提交的 GUI 和固件。日常使用时对准 A− 标记和 B 中位（+Y），再点 **Set Reference**。Return to Origin 会移动到 A− 和 B−。[旧版 Windows 下载](https://github.com/kliang04/medical-robotics-group2-arduino/releases/tag/v4-final-x)沿用旧设定流程。

当前使用 Arduino UNO R3 和 50 mm 笔臂。请先阅读 [V4 Reference 上机与四点标定说明](V4_QUICKSTART.md)。

- [主控固件](Arduino/PlotterV5/PlotterV5.ino) 和 [控制器](Arduino/PlotterV5/Controller.h)
- [Python 界面](Python/plotter.py) 和 [画布](Python/canvas_v5.py)
- [运动学](Python/kinematics.py) 和 [串口协议](Python/protocol.py)
- [V4 Reference 仿真测试](Tests/test_v5.py)

安装带 Tk 的 Python 3.12 后，在仓库根目录依次运行 `python -m pip install -r Python/requirements.txt` 和 `python Python/plotter.py`。可离线预览。实机运行前请抬笔并核对四个端点，程序会直接移到起画点，不会自动抬笔。

旧版固件、手册和接线图见 [V4.3 归档](https://github.com/kliang04/medical-robotics-group2-arduino/tree/v4.3-gui)。

[角度定义和算例](V4_QUICKSTART.md#v4-arm-angle-and-coordinates)
