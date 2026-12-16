# 第二组绘图机器人 · V4 Final

[下载 V4 Final](https://github.com/kliang04/medical-robotics-group2-arduino/releases/tag/v4-final-x) · V4 对应演示稿中的机械设计版本。固件和标定文件沿用 V5 内部标识，以兼容已安装的设备。

Windows 用户请运行 V4 Final 包中的 **Plotter_GUI_V4_50mm.exe**。界面实时显示 A 轴位移和 B 轴相对中位角度。

当前使用 Arduino UNO R3 和 50 mm 笔臂。请先阅读 [V4 Final 上机与四点标定说明](V4_QUICKSTART.md)。

- [主控固件](Arduino/PlotterV5/PlotterV5.ino) 和 [控制器](Arduino/PlotterV5/Controller.h)
- [Python 界面](Python/plotter.py) 和 [画布](Python/canvas_v5.py)
- [运动学](Python/kinematics.py) 和 [串口协议](Python/protocol.py)
- [V4 Final 仿真测试](Tests/test_v5.py)

安装带 Tk 的 Python 3.12 后，在仓库根目录依次运行 `python -m pip install -r Python/requirements.txt` 和 `python Python/plotter.py`。可离线预览。实机运行前请抬笔并核对四个端点，程序会直接移到起画点，不会自动抬笔。

旧版固件、手册和接线图见 [V4.3 归档](https://github.com/kliang04/medical-robotics-group2-arduino/tree/v4.3-gui)。

[角度定义和算例](V4_QUICKSTART.md#v4-arm-angle-and-coordinates)
