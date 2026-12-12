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
2. **打开软件。** 双击 `Releases/Item_36_GUI_2026-12-10/` 中的 `Plotter_GUI.exe`。程序内置实测默认标定（`9478B559189A412E`），无本地档时亦可离线看图。从源码启动时，先安装含 Tkinter 的 Python 3.10 或更高版本，再于 `Python/` 目录运行 `python -m pip install -r requirements.txt` 和 `python plotter.py`。
3. **断动力确认停止状态。** 保持 12 V 断开，点 **Refresh ports**，选实验台 UNO 端口 `COM4` 后点 **Connect**。软件会核对 `HELLO,5,120,KEATS2,<uid>,<boot>`。确认 `Status` 显示 `Align both axes at their marks` 或 `Connected · Run unavailable`，状态为 `IDLE`、两轴 PWM 均为零、编码器计数稳定。
4. **核对四个方向。** 让机构位于行程中部，抬笔并留足净空。手离开机构后插回 12 V。两轴分别选择 `counts`（A 可选 2、5、10；B 可选 2、5、20）。每次轻按一个方向键（↑ A+、↓ A−、→ B+、← B−），等该轴停稳再按下一个。内退时按钮追加 ` · retreat 2 counts`（A）或 ` · retreat 1 counts`（B）。

| 方向键 | 正向运动 | 反向键 |
| --- | --- | --- |
| ↑ A+ | 纸面 Y+，滑架向键盘移动 | ↓ A−，远离键盘 |
| → B+ | 纸面 X+，笔臂向右侧齿条摆动 | ← B−，向左摆动 |

### 首次记录五个点

1. 点击 **Recalibrate assembly** 展开五步顺序向导（平时收起）。按顺序点击单个主引导按钮：**1/5 A−** → **2/5 A+** → **3/5 B−** → **4/5 B+** → **5/5 Paper zero** → **Save & apply**（旁配 **Cancel**）。
2. 四个安全边界均会弹出确认窗（`Mark A min`、`Mark A max`、`Mark B min`、`Mark B max`），内含 **Confirm mark** 与 **Cancel**（窗内取消仅放弃本次确认；向导上的 **Cancel** 终止本轮教学并保留旧档）。
3. 第五步将两轴对齐中性刻线、纸面原点放在抬起的笔尖下，点 **5/5 Paper zero** 后显式点击 **Save & apply**，教学结束后向导自动收起。

### 下次开机或换纸

| 情况 | 操作 |
| --- | --- |
| 首次在新电脑连接或同装配/同纸 | 断 12 V 完成 USB 停止检查，手动对齐两轴中性刻线后点 **Reuse at marks**（手动对齐前务必拔下 12 V）。本地档为空且主板 UID 匹配时自动写入并激活工作区。 |
| 装配不变，换纸微调原点 | 先复用刻线，点 **Change paper zero**，点动到新原点，在 B 轴距中性刻线 ±2 counts 内点 **Set paper zero**。 |
| 更换笔臂、改变齿条啮合或丢失刻线 | 点 **Recalibrate assembly**，按五步向导重新标定。 |

## 绘图、记录与故障恢复

| 界面控件 | 纸上轨迹 |
| --- | --- |
| **点击白色画布** | 直接点击白色工作区画布加点（无数值输入框也无固定 `(1,1)` 按钮）。单点即 `Exp 1: Canvas point`，多点即 `Custom polyline`，配 **Undo point** 与 **Clear points**。 |
| **Exp 2: Square 2 mm** | 绘制边长 2 mm 的方形，纸面零点位于一个顶点。 |
| **Square side (mm)** | 自选整数边长 1–40 mm，笔从第一条边的中点起画，最后回到该点闭合。 |
| **Mirror X** / **Mirror Y** | 分别改变 X 或 Y 坐标的正负号。先选路径或尺寸，再设镜像并核对预览。 |

1. **抬笔试走。** 预览区原点位于底中轴线交点，曲边显示实际纸面范围（内置档约 `X -40.93..+38.10`、`Y -11.00..+83.59 mm`），正 Y 占据主要画面。末点纸面坐标与 `LINK_WARNING` 显示在诊断行，**Status** 为独立单行短句（`Ready` / `Ready · Click Run`）。点 **Preview** 后点 **Run** 并等待 `DONE`（`Run complete`）。反馈过久（≥350 ms）或未参考时隐藏笔尖标记。
2. **落笔绘图。** 保持抬笔，需要无笔迹进场时先运行 **Return to zero**。拔下 12 V 后落笔，手离开机构后恢复供电，重新选择图形和镜像，**Preview** 后 **Run**。
3. **回看结果。** 蓝线为规划轨迹，橙线为编码器估算轨迹，实际尺寸需在纸迹上测量。每次运行在当前标定文件旁的 `runs/` 保存 30 列 CSV，可用 **Export CSV**（`Export run CSV`）另存副本。按 **STOP**、确认两轴零输出、拔下 12 V 并点 **Disconnect** 后，用 **Replay CSV**（`Open run CSV`）离线回放。

### 停机与故障速查

**运动异常立即按 STOP。若仍在移动，或无法确认已停止，立即拔下黑色 12 V 插头。** 等机构完全静止再靠近。手动对齐刻线前拔下 12 V。

| 提示 | 处理动作 |
| --- | --- |
| 手动 **STOP** | 确认两轴零输出。重新对齐两轴刻线，点 **Reuse at marks** 后再次预览。 |
| `NO_FEEDBACK` | 拔下 12 V，检查编码器供电、插头及机构是否卡滞。排除原因，确认 STOP、两轴零输出且计数稳定，再点 **Clear fault**。回到 IDLE 后抬笔，确认净空再恢复 12 V，单独点动故障轴，然后复用刻线。 |
| 指令返回 `LIMIT` | 检查净空及标定边界。在保护区仅按界面允许的向内点动键。缩小图形或改变镜像再预览。 |
| `COAST` / `REVERSE` | 拔下 12 V，检查卡滞、零件松动、线缆牵拉及电机或编码器接线方向。排除原因后保持 12 V 断开，按板载 RESET，再做 USB 停止和四向检查。 |
| `LINK_WARNING` | 立即拔下 12 V（`Status` 显示 `STOP unconfirmed · Unplug 12 V`）。检查 USB 线与串口，主动断开并重连。确认 IDLE 且两轴零输出，重新对齐并复用刻线，再抬笔试走。 |
