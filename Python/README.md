# KEATS2 two-axis plotter

| Task | File | Purpose |
| --- | --- | --- |
| Run the plotter | [plotter.py](plotter.py) | Open this GUI for teaching, drawing and CSV replay on the Y+ board (`BB12D997`). The earlier Windows release uses `Plotter_GUI.exe` with its matching `FFB0C0FA` firmware. |
| Compare IK for the individual report | [compare_ik.py](compare_ik.py) | Compare the analytical and iterative solvers offline. |
| Run automated tests | `test_*.py` | Check the software, including CSV recording and simulated controller runs. |
| Inspect recording and replay | [run_log.py](run_log.py) | CSV columns, recording, validation, replay timing and trajectory reconstruction. |
| Inspect motion and calibration | [kinematics.py](kinematics.py), [protocol.py](protocol.py), [travel_wizard.py](travel_wizard.py), [travel_profile.py](travel_profile.py) | Path planning, controller communication, teaching and stored travel limits. |
| Read a legacy calibration | [commissioning_profile.py](commissioning_profile.py) | The travel-profile reader uses this module to validate optional S1 evidence in a v1 profile. |

## Running the desktop app

Start in the directory containing `plotter.py` with Python and Tkinter installed.

~~~powershell
python -m pip install -r requirements.txt
python plotter.py
~~~

Use the arrow keys to jog the raised pen. Up/down move A+/A− toward/away from the keyboard. Right/left move B+/B− toward/away from the rack. Both positive jogs increase raw and machine counts. The pen and paper directions are fixed. Teach all five marks after installing the matching protocol 5 firmware. The previous calibration stays in its original file.

Every experiment first returns to the calibrated paper zero and settles there. The **Exp 1** preset then moves to (1, 1) mm. **Experiment 2** draws the original 2 mm square from the paper zero at its corner. For a larger square, choose a side from **1–40 mm** in **Square side (mm)**. The custom square starts at the paper zero in the middle of the first edge, extends equally left and right, and closes at zero. **Mirror Y** places it on the other side of that edge. Changing a size, preset or mirror setting previews the path. Only **Run** starts it.

A dashed blue line shows the approach to paper zero. The machine has a manual pen. To keep the approach off the paper, lift the pen, select **Return to zero**, preview and click **Run**. After DONE, lower the pen and select the experiment. If the carriage starts in a limit guard band, first jog inward to the measured drawing area. When a long approach and the drawing together exceed the controller budget, preview and run the return separately.

For an offline outline, select a preset or a side length. For a measured preview, connect, align both witness marks and choose **Reuse at marks**, or teach and save the four limits and paper zero. The planner uses the current encoder position, the measured travel minus directional stopping margins and the two-axis geometry of the 50 mm arm. It checks the approach, the full path, the arm-angle envelope and the board's 120-segment / 120-second nominal budget. If the preview is rejected, a smaller square, a mirrored orientation or a start closer to paper zero can change which constraint is reached.

The blue line is the planned path and the orange line is the pen position reconstructed from the encoders. A 30-column CSV is saved next to the active profile under `runs/`. Use **Export CSV** to save a copy and **Replay CSV** when disconnected to play it back. Physical accuracy is measured on the paper.

During RUN the A rack resolves one count per 2°. On a moving ramp the controller can coast when the rack leads its reference by up to three counts (6°). After a power cut, A waits the full 150 ms coast window and at least 50 ms since its last coast edge before re-energizing. During an authorized RUN, an unpowered axis may relax by up to three net counts after the coast window or while holding position. Total travel from power-off must also fit the installed directional guard minus two counts and the axis coast cap. Each late count updates the PID position and postpones re-energizing that axis until 50 ms of quiet. Excess travel trips COAST. A wrong-direction count under power trips REVERSE. When A is stationary it enters a ±2° band. At a checkpoint, once A and B enter their bands with both outputs off, A can settle within one count of the nearest representable target (at most 3° from the commanded angle); B stays within ±0.6°. If an unpowered rack springs back out of the corner band on the approach side, the next correction aims for the nearest encoder count. This gives the rack one count to relax after cutoff. The dwell is 150 ms, with both encoders quiet over the last 50 ms. Compare the saved encoder trace with a direct measurement on paper.

## 连接、点动和工作区

1. 选择端口并连接。GUI 确认 `HELLO,5,120,KEATS2,<uid>,<boot>`、本次 STOP 回执与两轴零输出的实测状态。位置以 counts 和度显示。连接空闲、点动、标定期间，主机只按操作写命令。
2. 连接后分别选择 A 格数（80 PWM，2/5/10 格对应 55/70/110 ms）和 B 格数（50 PWM，2/5/20 格对应 55/65/120 ms）。默认均为 2 格。保护区自动切为向内单击 A 2 格或 B 1 格/45 ms。每次点按或按住方向键前，目视确认滑架、笔臂与线束在前方有足够净空。未记录的机械端点由操作者判断，首次可直接选用 A 10 格或 B 20 格。持续按住时，每步确认 STEP 和新鲜双轴零输出后才续发；松开即停续发。保护区只允许单击对应轴向内的小步。A 目的侧净空至少为步数加 max(17, 方向余量)，B20 加 max(22, 方向余量)，B 小步加 max(12, 方向余量)。同方向前两次稳定长步另留 A 8 格、B 12 格，即初始 A10 至少 35 格、B20 至少 54 格，随后分别至少 27、42 格。B20 允许停驱后再滑 20 格，额外 21 格即锁存 COAST。A 从额外 16 格起锁存。各方向绘图余量仅随实测滑行加 2 格上调。TIMER 或余量上调即停止续发，松开重按。方向键上、下、右、左对应 A+、A−、B+、B−。
3. 遇到 `NO_FEEDBACK` 时看诊断的脉冲内或停驱后首沿、峰值和最终位移。无沿显示为未见；串口故障时该诊断帧可能收不到。切断电机电源检查编码器供电、地线、接插件和净空。确认 STOP、两轴输出为零、计数稳定后，才可显式点击**Clear fault**回到停驱待机。清错后须单独验证受影响轴，随后重新绑定绘图区。同轴连续失败须断电排查，排除原因后再 RESET。其余硬故障保持锁存。
4. 新装配在安全端点和纸零处分别点相应记录键，顺序任选。四个端点提交前可核对当前 A/B 计数并取消。首次绘图需四向边界与纸零齐备、配置回显和磁盘校验成功。首次纸零同时作为两轴实体刻线 W；A 选择前后均有制动余量的位置，B 对准可重复的中性刻线。机械硬止挡不适合作为带电探路点。
5. 已有同轴向型号的合格 v2 档且板号、实物和工具一致时，对准两条刻线，点一次**Reuse at marks**。之后可任意单独更新某一端点或纸零，板端确认成功后自动保存新修订。换纸零保留永久 W，B 相对 W 容差为 ±2 counts。更换实际装配时，选择**Recalibrate assembly**。普通重连后板端仍监视已知端点。显式重标定须在两轴停稳后收到板端确认，才开放教学窗口；启动坐标、已观测总跨度和滑行余量继续有效，旧档案保留至五点重新保存。对准真实刻线后，**Reuse at marks** 可在同次开机内直接重新绑定保存的工作区，无须硬件复位。
6. 当实测方向余量超过已保存值时，板端撤销原绘图权限并清队列。绘图初始余量为 A 各 3 格、B 各 12 格，按该方向实际超程加 2 格学习。COAST / REVERSE 点动故障后两轴保持停驱，界面和 CSV 给出关驱原因、trip/off、方向峰值及 300 ms 观察窗末位置。锚点仍有效时，回到允许位置并点**Save and apply**更新余量。STOP 后对准刻线再点**Reuse at marks**。内框不足或档案校验失败时保持停驱，保留原文件。

默认使用 `%LOCALAPPDATA%/7MRI0060/Plotter/travel-profile.json`。检测到旧 A 轴坐标系或合法 v1 档时，程序使用同目录下的独立新槽 `travel-profile.y-plus.json`，需重新教五点。旧档原样保留。也可通过 `python plotter.py --travel-profile PATH` 指定文件。无需准备 `.station.json`。校准档案包括板号、装配、符号、比例、刻线、四边、余量、纸零和 SHA-256。

| 轴 | 编码器引脚 | H 桥方向及 EN | x2 counts/rev |
| --- | --- | --- | --- |
| A，EMG30 滑架 | D2、D10 | D4、D5、D6 | 180 |
| B，Pololu #5222 摆臂 | D3、D11 | D7、D8、D9 | 1494 |

## 离散 PID 与 G2

固件按约 5 ms 的控制节拍计算，使用实测 dt，按路径段插值轴角目标。两轴使用误差比例、条件积分抗饱和和实测速度低通微分，切换方向时先撤 EN。进入到位带时 PWM 与积分清零，STOP、故障及任务完成清除控制历史。遥测的 PWM 是带符号的实际施加值。

| 轴 | Kp | Ki | Kd | 微分滤波 | 积分限幅 | 起动/最大 PWM | 到位带 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 6.5 | 0.20 | 0.010 | 40 ms | ±16 | 70/80 | ±1.0° 跟踪，±2.0° 捕获，停稳见上 |
| B | 7.0 | 0.25 | 0.020 | 40 ms | ±10 | 40/50 | ±0.6° |

板端约每 50 ms 发 STATE。仅在 RUN 期间，主机收到新的同任务 RUN 样本时约每 200 ms 续约；板端从样本发出时间计算，失约约 1 s 切断驱动。点动由板端短脉冲截止。板端通信失约、TX 等待超时或组合 ERI 先关两路 EN 和四路方向。主机遇到通信错误等撤权事件时，整起故障最多自动尝试一次裸 STOP，并以固定 2 秒等待同 boot 下一代停驱证据。确认超时显示 `LINK_WARNING`，对该句柄的读、可读字节查询和写均停止。显式断开重连后重新对准刻线并确认档案。

## 实验同图、CSV 和回放

蓝线是计划，橙线是同一纸零和比例下以编码器 counts 经 FK 重建的轨迹。缺样会断开橙线并在 CSV 记录 GAP。纸面实迹应单独尺量并与两条曲线对照。

每次运行自动在有效档案旁的 `runs/` 写入 30 列 UTF-8 CSV。PLAN 保留计划与接近段，SAMPLE 把同一 STATE 的板时钟、原始计数、目标和实测轴角、PWM、计划及反馈 XY 关联在一起，EVENT 记录 START、DONE、STOP、FAULT 等结果。也可手动**Export CSV**。断开后用**Replay CSV**打开 CSV，按原采样间隔回放。

## 个人报告的离线运动学分析

运行 `python compare_ik.py --output results --csv-only` 可导出逐目标状态、迭代数、用时和以 FK 回代的残差（mm）。要生成工作空间和残差图，先在分析用 Python 环境安装 `matplotlib`，再去掉 `--csv-only`。用 `--travel-profile PATH` 可按实测 v2 档案的内框与比例取样。无档案时图上标注 nominal。比较复用了 50 mm 笔臂模型，两个求解器使用相同目标和关节约束。CSV 对应模型误差；整机报告另附实测纸迹或定位误差。PID 对比使用相同目标、负载和初始姿态的多组实测数据。

## KEATS 小组评分对照

| 评分项 | 分值 | 演示证据 |
| --- | --- | --- |
| CAD/3DP 与硬件集成 | 1 | 指示打印底座、臂与电机轴连接、持笔机构和整机布线。 |
| Arduino 底层 | 1 | A/B 正反向和编码器角度换算，双轴与整机 PID 的目标角、实测角及 PWM。 |
| Python 高层 | 1 | FK 与解析 IK、GUI 通信和分析，以及与整机集成。 |
| 整机实验 | 2 | 全组协作 0.4，单点实验 0.8，多点实验 0.8。出示纸迹、计划与编码器重建以及对应 CSV。 |

评分来源为课程归档的 *Group Demonstration Assessment Criteria.pdf*。小组演示限 5 分钟，另有 10 分钟问答。

## 离线回归与实机验收边界

在开发树的 `Plotter` 目录运行下列命令。Tk 测试需要桌面会话，E2E 使用该目录的 `test_firmware.py` 和 `firmware_test` 来编译管道模拟器。设置 `PLOTTER_E2E_EVIDENCE` 可另存两次实验 CSV、v2 JSON 与原始模拟串口日志。

~~~powershell
$course = 'E:/MEng/7MRI0060 Applied Medical Robotics (26~27 SEM1)'
$python = Join-Path $course '.venv-plotter/Scripts/python.exe'
$env:CXX = 'C:/msys64/ucrt64/bin/g++.exe'
$env:PLOTTER_FIRMWARE_SOURCE = Join-Path $course 'Final Demo/Arduino/PlotterController/PlotterController.ino'
$env:PLOTTER_LEGACY_PROTOCOL = '0'
& $python -B -m unittest -v test_plotter_inputs test_plotter_gui test_s2_ui test_s2_e2e
& $python -B -m unittest discover -s . -p 'test_*.py' -v
~~~

正式构建使用 `arduino:renesas_uno:unor4wifi`、Renesas UNO core 1.6.0 和 C/C++ `-fstack-usage`。主栈预算包含中断嵌套，上限 896 B。模拟与静态构建证据仅用于软件验收。断动力台架、带电整机、纸面误差、真实 EN 脉宽和中断时延需另行批准并测量。

## S1 中段维护

S1 的中段点动、草稿采集和冻结回归保存在开发树 `medical-robotics-group2-arduino-redone-v3/Plotter`。需要维护 S1 时，在该目录使用 `commissioning_ui.py`、`commissioning_protocol.py` 和配套的 `MidspanCommission/MidspanCommission.ino`。该入口使用 `HELLO,MC,1`。最终交付的 `commissioning_profile.py` 负责校验 v1 旅行档案中的可选 S1 证据。

KEATS2 的 A 轴开机相对位置与本次观测总跨度分别受 ±440 格及合计 440 格限制。B 轴开机坐标限于 ±500 格，同一开机内两端合计最多 500 格（约 120.48°）。五点标定可跨越两侧约 55°，请在 B 中性刻线记纸零；绘图把 B 轴限制在相对纸零和中性刻线均不超过 ±55° 的近零解分支，并与实测内框取交集。实际可画范围还须满足实测端点与各方向刹车余量。A 两格在第二个合格沿或 55 ms 总截止停驱；35 ms 内无首沿即停，已有顺向沿但随后 35 ms 无进展则按 TIMER 停驱。
