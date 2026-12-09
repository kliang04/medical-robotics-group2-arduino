# 双轴绘图仪用户手册

English manual · [Markdown](User_Manual.md) · [PDF](User_Manual.pdf)

## 认识机器与接线

A 轴滑架带动笔沿纸面 Y 方向上下移动，B 轴摆臂带动笔尖沿 X 方向左右摆动。抬笔和落笔均需手动操作，先拔下黑色 12 V 电机插头。

**改线前先拔下 USB 和 12 V。** USB 为 UNO R4 WiFi 和两个编码器供电。12 V 电源正极接 L298N 的 VS，负极接 GND。将 UNO GND、L298N GND、电源负极及两根编码器绿线共地。取下 ENA、ENB 跳线帽以启用 PWM 控制。

| 连接 | A 轴 · EMG30 滑架 | B 轴 · Pololu #5222 摆臂 |
| --- | --- | --- |
| 编码器 A / B 通道 → UNO | 蓝 → D2，紫 → D10 | 黄 → D3，白 → D11 |
| 编码器供电 / 地 | 棕 → UNO 5V，绿 → GND | 蓝 → UNO 5V，绿 → GND |
| 电机线 → L298N | 红 → OUT1，黑 → OUT2 | 红 → OUT3，黑 → OUT4 |
| UNO → L298N 方向控制 | D4 → IN1，D5 → IN2 | D7 → IN3，D8 → IN4 |
| UNO → L298N 使能（PWM） | D6 → ENA | D9 → ENB |

![接线图：插头方向、控制引脚和两路供电](../Wiring/wiring-diagram-en.png)

查看原尺寸接线图 · [PNG](../Wiring/wiring-diagram-en.png) · [SVG](../Wiring/wiring-diagram-en.svg)

## 启动与标定

1. **准备主板。** 拔下黑色 12 V 插头，抬笔，检查滑架两侧及笔臂摆动范围。实验台可直接使用已烧录 `BB12D997` 的主板。若需烧录另一块 UNO R4 WiFi，在 Arduino IDE 打开 [PlotterController.ino](../Arduino/PlotterController/PlotterController.ino)，选择板型与端口，通过 USB 上传，再关闭串口监视器。
2. **打开软件。** 双击 V4.2 Y+ Windows 成品包中的 `Plotter_GUI.exe`。从源码启动时，先安装含 Tkinter 的 Python 3.10 或更高版本，再于 `Python` 目录运行 `python -m pip install -r requirements.txt`，然后运行 `python plotter.py`。
3. **断动力确认停止状态。** 保持 12 V 断开，点 **Refresh ports**，选实验台 UNO 端口 `COM4` 后点 **Connect**。其他电脑以实际端口为准。软件会核对 `HELLO,5,120,KEATS2,<uid>,<boot>`。确认状态为 `IDLE`、两轴 PWM 均为零、编码器计数稳定。
4. **核对四个方向。** 让机构位于行程中部，抬笔并留足净空。手离开机构后插回 12 V。两轴各选 2 格。每次轻按一个方向键，等该轴停稳再按下一个。

| 方向键 | 正向运动 | 反向键 |
| --- | --- | --- |
| ↑ A+ | 纸面 Y+，滑架向键盘移动 | ↓ A−，远离键盘 |
| → B+ | 纸面 X+，笔臂向右侧齿条摆动 | ← B−，向左摆动 |

### 首次记录五个点

1. 保持 B 臂接近中位，点动 A 到两侧安全边界，留出刹车空间。停稳后分别点 **Mark A min**、**Mark A max**，每次点 **Confirm mark** 确认。让 A 回到有净空的位置，再以同样方式记录 **Mark B min**、**Mark B max**。
2. 将滑架和中位笔臂各自对准刻线，把纸面原点放在抬起的笔尖下，点 **Set paper zero**。最后一个有效标记会触发保存。若 **Save and apply** 仍可用则点击，等到界面显示 **Paper workspace active · PEN**。

### 下次开机或换纸

| 情况 | 操作 |
| --- | --- |
| 同一装配、同一张纸 | 断 12 V 完成 USB 停止检查，对齐两轴刻线，点 **Reuse at marks**。手动对齐前务必拔下 12 V。 |
| 装配不变，换纸微调原点 | 先复用刻线，点 **Change paper zero**，点动到新原点。B 轴与中位刻线相差不超过 2 格时，点 **Set paper zero**。 |
| 更换笔臂、改变齿条啮合或丢失刻线 | 点 **Recalibrate assembly**，重新记录全部五点。实验台 Y+ 标定文件为 `travel-profile.y-plus.json`。 |

## 绘图、记录与故障恢复

| 界面控件 | 纸上轨迹 |
| --- | --- |
| **Exp 1: Point (1,1) mm** | 从纸面零点移动到 (1,1) mm。 |
| **Exp 2: Square 2 mm** | 绘制边长 2 mm 的方形，纸面零点位于一个顶点。 |
| **Square side (mm)** | 自选整数边长 1–40 mm。笔从第一条边的中点起画，最后回到该点闭合。 |
| **Mirror X** / **Mirror Y** | 分别改变 X 或 Y 坐标的正负号。先选尺寸或预设，再设镜像并核对预览。 |

1. **抬笔试走。** 选图形后点 **Preview**。断开主板时也可预览轮廓。蓝线为规划轨迹，蓝色虚线表示起画前回到纸面零点的路径。确认实测工作区已启用且沿途有净空后点 **Run**，等待 `DONE`。
2. **落笔绘图。** 保持抬笔，选 **Return to zero**。若需要回零，点 **Run**，等待 `DONE` 且两轴输出归零。拔下 12 V 后落笔，手离开机构后恢复供电。重新选择图形和镜像，预览后运行。
3. **回看结果。** 橙线是根据编码器读数估算的笔尖轨迹。实际尺寸需在纸迹上测量。每次运行自动在当前标定文件旁的 `runs/` 保存 30 列 CSV。可用 **Export CSV** 另存副本。按 **STOP**，确认两轴零输出，拔下 12 V 并点 **Disconnect**，再用 **Replay CSV** 回放。

### 停机与故障速查

**运动异常立即按 STOP。若仍在移动，或无法确认已停止，立即拔下黑色 12 V 插头。** 等机构完全静止再靠近。手动对齐刻线前拔下 12 V。

| 提示 | 处理动作 |
| --- | --- |
| 手动 **STOP** | 确认两轴零输出。重新对齐两轴刻线，点 **Reuse at marks** 后再次预览。 |
| `NO_FEEDBACK` | 拔下 12 V，检查编码器供电、插头及机构是否卡滞。排除原因，确认 STOP、两轴零输出且计数稳定，再点 **Clear fault**。回到 IDLE 后抬笔，确认净空再恢复 12 V，单独点动故障轴，然后复用刻线。 |
| 指令返回 `LIMIT` | 检查净空及标定边界。在保护区仅按界面允许的向内点动键。缩小图形或改变镜像再预览。 |
| `COAST` / `REVERSE` | 拔下 12 V，检查卡滞、零件松动、线缆牵拉及电机或编码器接线方向。排除原因后保持 12 V 断开，按板载 RESET，再做 USB 停止和四向检查。 |
| `LINK_WARNING` | 立即拔下 12 V。检查 USB 线与串口，主动断开并重连。确认 IDLE 且两轴零输出，重新对齐并复用刻线，再抬笔试走。 |
