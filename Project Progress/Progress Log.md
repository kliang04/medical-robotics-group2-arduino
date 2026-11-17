# Applied Medical Robotics Group 2 进展日志

按日期保留阶段检查和重要进展。每次记录已确认的成果、待验证的状态和下一步。

## 2026-11-10 Week 6 演示前核对

### 已确认

- GitHub `main` 的最新提交 `2119331` 包含 `MotorA_Calibrate/MotorA_Calibrate.ino` 和 `PID/PID.ino`。前者可发正反向 PWM 脉冲并输出编码器计数，后者实现 Motor A 位置控制并输出目标和实测角度。当前目标固定为 30°，`Kp=4.1`，`Ki=Kd=0`。 [GitHub 提交](https://github.com/kliang04/medical-robotics-group2-arduino/commit/211933139fd109fed0dfe8d57331d27cecd207d7)
- 已有概念草图、Fusion 布局、零件 STL 和部分切片。CAD 文件夹中有新版顶板 `Top_Plate_Redone.stl`。打印清单的状态栏为空，打印数量、零件配合和部分装配待实物确认。 [打印清单](<../Sliced_Files/checklist.xlsx>)
- Group 2 的 Gantt 和 RACI 文件已准备。Gantt Task 05 已有 Motor A 校准和试转代码，适合标为进行中。两轴测试和 Teams 提交状态待确认。

### 待完成或验证

1. **Motor A 实测。** 量输出轴一整圈的编码器计数并写回 `COUNTS_PER_REV`。代码中现用的 `360` 待校准。验证反馈方向与实际 30° 转角，保存目标和实测角度的响应曲线。
2. **Motor B 与两轴控制。** 验证编码器读数、方向和正反向 PWM，测出每圈计数。加入第二轴位置闭环，并验证两轴实物运行。
3. **机械装配。** 按最新版 CAD 核对打印件、笔夹与驱动安装，确认有效行程和装配间隙。保留现场照片或测试记录。
4. **Week 5 FK、工作空间和 GUI。** 用最终机构几何实现正运动学并绘制笔尖工作空间。课程串口示例可作为起点，需接通 GUI 的双轴目标发送和 Arduino 的两轴位置回传。 [Week 5 Lab Agenda](<../Course Materials/files/Week 5/Lab 5.1 Agenda.pdf>)
5. **Week 6 解析 IK。** 演示后实现从 GUI 目标坐标到两轴设定值的转换，再通过回传位置和 FK 绘制实测笔尖轨迹。 [Week 6 Lab Agenda](<../Course Materials/files/Week 6/Lab 6.1 Agenda.pdf>)

### 2026-11-11 课内节点

- 演示前通过 Teams 提交 `Gantt-Group2.xlsx` 和 `RACI-Group2.xlsx`。阶段演示每组最多 6 分钟，说明已做的工作、成员贡献和下一步。
- 伦敦时间 17:00 前通过 Teams 提交 `PSR-Group2-Wk6.xlsx`。本次找到课程模板，填写和提交待确认。 [Week 6 演示与提交要求](<../Course Materials/files/Week 5/Lab 5.3 Demo at Week 6 (not assessed).pdf>)

本次核对覆盖 GitHub 源码、课程要求和本地文件。电机与装配以实物测试记录为准，交付以 Teams 提交记录为准。

## 2026-11-10 本地项目路径英文化

- `F:\MEng` 下发现的 11 个中文目录和 7 个中文文件名都位于 Applied Medical Robotics 项目中。主要目录改为 `Course Materials`、`Project Design` 和 `Project Progress`。
- 已同步更新课件归档规则、日志链接、Fusion 工具脚本及其使用的本地报告路径。Fusion 导出脚本按自身位置定位项目，保留 CAD 模型和课件的原始文件内容。
- 软件若保存了旧的绝对路径，从新目录重新打开文件即可更新最近记录。Fusion 中按旧目录登记的自定义脚本可从新 `Tools` 目录重新添加。

## 2026-11-10 Week 6 编码器参数确认

- 据组员转述，TA 确认 Motor A 输出轴每转对应 360 个编码器计数。GitHub 提交 `2119331` 的 `PID/PID.ino` 已设为 `COUNTS_PER_REV = 360.0f`。此前核对中的“确认每圈计数”已完成。
- 下一步是上板核对反馈方向与实际 30° 转角，记录目标和实测角度的响应曲线。

## 2026-11-11 Week 6 顶板四角 stand 插口加深

- 在 Fusion 当前打开的 `Top Plate Redone` 中核对原始特征：基础板厚 1.5 mm（`Extrude1`），底面四角凹槽深 0.5 mm（`Extrude2`）。直接再切深 10 mm 会超出原板厚。用户确认采用四角围边向下延长 10 mm 的方案，形成 10.5 mm 的插入口深度。
- 已在原草图四个 L 形围边轮廓上增加末尾拉伸特征 `Stand sockets - extend downward 10 mm`，参数为 `stand_socket_extension = 10 mm`。沿用原配合轮廓和 2.5 mm 壁厚，四角向下延长，新增体积约 19,000 mm³。修改前的当前模型已另存本地 F3D 备份。
- 已确认新增特征健康、四角端面面积均为 475 mm²、结果仍为一个实体。用修改前后实体差集确认新增材料位于原底面以下（Z = -10 至 0 mm）。导出 STL 使用毫米单位，边界尺寸为 200 × 200 × 33.5 mm；网格边均由两个三角形共享，未发现开口边或非流形边。
- 当前 Fusion 文档中已完成修改，并已导出本地修改版 F3D 和 STL；未执行 Fusion 云端保存。相关文件：[修改版 F3D](<../CAD_Models/redone/StandSocketExtension-2026-11-11/Top_Plate_Redone_Stand_Sockets_10mm_Extension.f3d>)、[打印用 STL](<../CAD_Models/redone/StandSocketExtension-2026-11-11/Top_Plate_Redone_Stand_Sockets_10mm_Extension.stl>)、[修改前备份](<../CAD_Models/redone/StandSocketExtension-2026-11-11/Top_Plate_Redone_before_socket_extension.f3d>)、[几何检查报告](<../CAD_Models/redone/StandSocketExtension-2026-11-11/modification_report.json>)、[STL 检查](<../CAD_Models/redone/StandSocketExtension-2026-11-11/stl_validation.json>)。
- 待验证与下一步：本次沿用原有名义配合间隙；尚未对已打印 stand 进行实物插入、松紧、摇晃或承载测试。先试插或打印单角配合试件，再确认最终打印与装配；插入长度增加本身不构成稳定性验证。

## 2026-11-11 Week 6 修正顶板避让口与横杆滑轨配合

- 在 Fusion 的 `Assembled Robot Redone` 总装内检查实际引用的 `Top Plate Redone:1`、`Redone Bar:1` 与两根 `Guide Rail`。前一版的连续围边没有沿用顶板已有的两处滑块避让口；本次在总装所用顶板源模型修正，两处避让口向下贯通新增围边。四角新增 9.5 mm 深度，加上原槽 0.5 mm，**总槽深为 10 mm**。本条修正版取代上一条 10.5 mm 顶板用于后续试装和打印。
- 实测 CAD 中滑轨为 8 × 8 mm，横杆原两侧开口宽分别为 8.5 mm 和 10.5 mm，均带三角形上部。按较紧一侧的尺寸将两孔统一为 **8.5 × 8.5 mm 矩形**，按实际装配轴线居中，单边名义间隙 0.25 mm；左右贯通长度分别保持 30 mm 和 20 mm。原横杆和皮带夹块在可编辑模型内仍为两个实体，另导出两者合并的单实体打印 STL。
- 已在当前总装确认两件实际加载修正后几何，零件位置保持原样，当前位置横杆与两根滑轨干涉数为 0。顶板新增围边位于旧底面以下，和沿滑轨平移的横杆/夹块在高度上保有 1.4 mm 间隔。STL 独立检查确认顶板四槽深 10 mm、横杆两端全长矩形尺寸正确，顶板及合并横杆打印网格均封闭。
- 本地已保留源模型备份和 [修正版文件](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11>)，包括顶板和横杆 F3D、打印 STL 与 [总装 STEP](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/Assembled_Robot_Redone_Motion_Clearance.step>)。Fusion 源文档已发起保存，最后核对云端仍显示 v1，未确认新云端版本。详见 [总装核对记录](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/assembly_revision_validation.json>) 与 [横杆打印网格检查](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/fused_bar_print_stl_validation.json>)。
- 下一步：用实际打印滑轨和 stand 试装，检查矩形孔滑动松紧、两个避让口的实际通行、全行程及摇晃；本次数字几何检查不替代实物验证。


## 2026-11-11 Week 6 Fusion 云端总装更新

- 在 Fusion 的 `kenny / Admin Project` 中，将修正版导入总装实际引用的两个原文件。 `Top Plate Redone` 和 `Redone Bar` 均已处理完成并更新到 v2，顶板四角总槽深 10 mm 并保留两处滑块避让口，横杆两端滑轨开口均为 8.5 × 8.5 mm 矩形。 [修正版 F3D](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11>)
- 将 `Assembled Robot Redone` 的两处引用更新到 v2 并保存总装 v3。重新打开云端 v3 后确认两件几何和引用版本正确，装配特征与关节无警告。保存前比对顶板、横杆及两根导轨的位置，四者均未移动。横杆与两根滑轨在当前姿态的 CAD 干涉数为 0。 [Fusion 云端总装](https://mykcl2135.autodesk360.com/g/projects/D20250228886464476/data/dXJuOmFkc2sud2lwcHJvZDpmcy5mb2xkZXI6Y28uNnA5TUoxakhRVHFMWlN4VHUwYjVWdw/dXJuOmFkc2sud2lwcHJvZDpkbS5saW5lYWdlOnp5bXdGUnMwUUdtVTlhME5OZnRIRXc)
- 实物配合待验证。下一步用打印件核对 stand 插入深度、两端滑动松紧和滑块全行程通行。


## 2026-11-11 Week 6 顶板切片支撑检查

- Bambu Studio 对 [10 mm 修正版顶板 STL](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/Top_Plate_Redone_10mm_Depth_Slider_Reliefs.stl>) 的对照切片确认，原工艺的顶部 Z 距离为 16 mm，超过当前摆放下顶板底面和插槽顶面离热床的 9.5–10 mm，切片没有支撑。仅将顶部 Z 距离改为 0.20 mm 并使用原树状自动支撑后，生成支撑和支撑面共 28.12 g。对照后恢复原工艺值。打印前将该项设为 0.20 mm 并重新切片，打印后的支撑拆除和 stand 配合待验证。


## 2026-11-11 Week 6 顶板摆放与支撑用料对比

- 对同一个 [10 mm 修正版顶板 STL](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/Top_Plate_Redone_10mm_Depth_Slider_Reliefs.stl>) 使用 Bambu Lab A1、PLA Basic、0.4 mm 喷嘴和当前 0.16 mm 顶部 Z 距离做对照切片。原摆放为凸台朝下，默认树状自动支撑 36.49 g。改为四角 stand 插槽朝下，默认树状自动支撑 28.32 g，苗条树 23.91 g。各重量包含支撑、支撑面及适用的过渡层。
- 苗条树预览在四角插槽顶面和四条框边下均有支撑。对照后恢复原摆放和样式。建议采用插槽朝下与苗条树的组合重新切片。打印质量、支撑拆除和实物配合待验证。

## 2026-11-11 Week 6 甘特图归档与上传

- 英文日期版 `Gantt-Group2.xlsx` 已归档到 `Project Progress`，本地副本与原版的 SHA-256 一致。已上传到个人 Google Drive 的 `medical_robotics` 文件夹，并验证链接可打开 Excel 工作簿。组员访问权限待添加。 [本地工作簿](<Gantt-Group2.xlsx>) · [Drive 工作簿](https://docs.google.com/spreadsheets/d/1fyCpwkl-4XF_NXSYdDsmQF890t2VPeT_/edit?usp=drive_link&rtpof=true&sd=true)

## 2026-11-11 Week 6 阶段演示准备

- Group 2 的五页英文演示文稿和逐页讲稿已准备。内容包括 Fusion 总装 v3、顶板支撑用料对比、Motor A 控制程序、后续实物验证和双轴联调。预计用时 5 分 20 秒。 [阶段演示](page://page_f64bfec462588191bf113d26eb21ab6c)
- 按 RACI 拟定由 Jason 讲 CAD、Jiayue 讲打印和 Motor A、Ava 讲联调计划。下一步由组员确认分工并走一遍换人和演示节奏。


## 2026-11-11 Week 6 装配固定方式核对

- 核对现有总装。顶板的四个 10 mm 深插槽与 stand 顶端定位，现有模型没有对应的锁紧孔。槽口与 stand 顶端的名义外包尺寸均为 45 × 45 mm，实物配合待试插。若需要搬运时防止脱落，应另加可拆机械锁止。
- 两根 Guide Rail 各有两个 Ø3.3 mm 通孔，螺丝头位置为 Ø6 × 2 mm 平底沉孔，与顶板四个约 7 mm 深的 Ø2.7 mm 盲孔对齐。装配建议先把横杆套进两根滑轨，再试配四颗金属低头螺丝并检查全行程。低头 M3 × 10 是候选，顶板盲孔的攻牙和打印件实际尺寸待核对。 [CAD 检查数据](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/live_assembly_inspection.json>)


## 2026-11-11 Week 6 Motor A 现场脉冲与编码器方向核对

- 用户在 Lab 用 UNO R4 WiFi 和 `MotorA_Calibrate.ino` 发送了正反向短脉冲。按约定的连续读数顺序，清零后 `f` 为 −58 counts，随后 `r` 为 −3 counts，两个脉冲的计数变化分别为 −58 和 +55。由此核对正控制输出应使用 `MOTOR_SIGN = -1`，与当前 PID 源码一致。 [Motor A 校准程序](<../codes/MotorA_Calibrate/MotorA_Calibrate.ino>) · [PID 程序](<../codes/PID/PID.ino>)
- 下一步在接线保持一致的情况下测试相对上电位置的 +30° 指令，记录 `Target`、`Current` 和实物轴的转角。30° 闭环响应和稳定性待实测。


## 2026-11-11 Week 6 Motor A 30° 闭环现场初测

- 用户在 Lab 将现有 `PID.ino` 烧录到 UNO R4 WiFi。目标为 +30°，串口报告 `Counts:27`、`Target:30`、`Current:27`。在 360 counts/rev 的换算下，反馈角度距离目标 3°。结合正反向脉冲结果，已确认 Motor A 的反馈方向和单轴闭环基本运行。 [PID 程序](<../codes/PID/PID.ino>)
- 本次记录来自编码器反馈。实物转角、稳定时间和重复性待确认。下一步观察读数是否稳定在 27°，再按所需精度决定是否微调 PID。


## 2026-11-11 Week 6 Motor A 积分试调

- 目标为 +30°。原比例控制的串口反馈为 27 counts。用户报告 `Ki = 0.5` 时读数为 29 counts。按 360 counts/rev 换算，此时离目标 1°，对应一个编码器计数。 [PID 程序](<../codes/PID/PID.ino>)
- 若 `Ki = 0.5` 的反馈持续稳定且无来回摆动，采用该设置作为 Motor A 现场测试参数。稳定时间、过冲、重复性及实物转角待确认。


## 2026-11-11 Week 6 Motor A 积分试调复核

- 用户继续观察 `Ki = 0.5` 的 +30° 测试，陆续报告 26、29、36、26 counts。以 360 counts/rev 换算，已观测到至少 6° 过冲，随后低于目标 4°。先前的 29 counts 为过程值，稳定性待复核。
- 建议停止这轮试验，先恢复 `Kp = 4.1`、`Ki = 0`、`Kd = 0`，从相同物理起点复测并保存完整曲线。后续若需缩小稳态误差，再对积分累积及目标附近的输出做调整。 [PID 程序](<../codes/PID/PID.ino>)


## 2026-11-11 Week 6 Motor A 比例控制复测

- 用户在 Lab 将 Motor A 的 `Kp` 调到 6.5，第一次报告 33 counts。随后重新启动，报告最终停在 29 counts，目标为 30°。按 360 counts/rev 换算，这次停稳反馈误差为 1°。该轮按前文单独调整 `Kp` 的设置记录，`Ki` 和 `Kd` 默认为 0。 [PID 程序](<../codes/PID/PID.ino>)
- 后续核对编码器接线静止时的读数稳定性，并从同一物理起点复测，记录峰值和停稳值。该反馈角度来自编码器换算，实物角度和重复性待确认。


## 2026-11-11 Week 6 Motor A 多次重启复测

- 用户报告 Motor A 多次重启后均能接近 +30°，其中一次停稳反馈为 29 counts。此前一次报告从 27 到 37 counts 后停住，轴是否同步运动及当时接线状态未确认。现阶段保留用户在 Lab 试用的 `Kp = 6.5` 作为演示候选值，`Ki` 和 `Kd` 按前述试验设为 0。
- Week 4 Lab 要求绘制目标角与当前角的曲线，未指定 30° 或固定容许误差。下一步保留一条完整曲线，核对停稳值、过冲和编码器接线稳定性。Motor B 与双轴串口联调仍待完成。 [Week 4 Lab 要求](<../Course Materials/files/Week 4/Lab 4.1 Agenda.pdf>)


## 2026-11-11 Week 6 Motor B 短脉冲校准程序

- 用户报告已接好 Motor B 引脚。新增独立校准草稿，使用 D3/D11 读取编码器，D7/D8/D9 驱动 B 通道，D4/D5/D6 保持低电平。通过 UNO R4 WiFi 官方核心 1.6.0 编译。桌面模拟验证上电空闲、正反脉冲、200 ms 自动停止和计数清零。 [Motor B 校准程序](<../codes/MotorB_Calibrate/MotorB_Calibrate.ino>)
- 下一步在 Lab 确认 Motor B 的两次脉冲都能停稳且计数变化符号相反，再测输出轴每圈计数和位置闭环。实物驱动与反馈仍待验证。


## 2026-11-11 Week 6 Motor B 校准程序交付

- 经用户确认，将编译通过的 Motor B 校准程序提交到项目私有 GitHub 仓库的 `lab/motor-b-calibrate` 分支。读回的 GitHub 文件与本地源文件逐字节一致。下一步在 Lab 下载并烧录，核对正反脉冲和编码器读数。 [提交 0c609d9](https://github.com/kliang04/medical-robotics-group2-arduino/commit/0c609d974ecbb915a80c1bc897aad2cbea3b4d45)


## 2026-11-11 Week 6 Motor B 正反转现场初测

- 用户在 Lab 用 `MotorB_Calibrate.ino` 发送 `f` 和 `r`，报告 Motor B 可转动，串口 `Counts` 一直为 0。B 通道驱动已响应，编码器反馈待排查。 [校准程序](<../codes/MotorB_Calibrate/MotorB_Calibrate.ino>)
- 下一步确认编码器 5 V 供电和共地，并逐一核对 D3、D11 的信号线及插头。恢复计数后记录两次短脉冲的方向，再校准每圈计数。


## 2026-11-11 Week 6 Motor B 编码器反馈恢复

- 用户确认 Motor B 原先计数为 0 的原因是编码器 Vcc 接线未接好。修复后报告 `f` 后 −290 counts，随后 `r` 后 +21 counts。按清零后连续读数的顺序，两次变化分别为 −290 与 +311，编码器对两种驱动方向都有反馈。 [校准程序](<../codes/MotorB_Calibrate/MotorB_Calibrate.ino>)
- 若后续 Motor B 位置程序沿用此引脚及驱动方向定义，正控制输出应使用符号 −1。下一步确认 Motor B 型号及输出轴每圈计数，再试小角度闭环。双轴联调仍待验证。


## 2026-11-11 Week 6 Motor B 小角度闭环程序

- 新增独立的 Motor B +10° 测试程序。按现有正反脉冲设置反馈符号 −1，暂按 Pololu 250:1 #5222 与单通道双边沿计数估计 1494 counts/rev。使用比例控制，需串口命令才启动，设置 PWM 上限和反馈、行程与时间停止条件。 [测试程序](<../codes/MotorB_PositionTest/MotorB_PositionTest.ino>)
- 已用 UNO R4 WiFi 官方核心编译。桌面模拟验证上电空闲、方向、目标范围、异常停止和手动停止。Motor B 型号、编码器比例及物理 10° 响应待现场验证。
- 经用户确认，将测试程序提交到项目私有仓库的 `lab/motor-b-calibrate` 分支，下载副本已与编译通过的源码逐字节比对。 [提交 c0a69b7](https://github.com/kliang04/medical-robotics-group2-arduino/commit/c0a69b7d3b4304fdf16599168d90b791a91b6224)


## 2026-11-11 Week 6 Motor B +10° 闭环现场初测

- 用户在 Lab 运行 +10° 测试程序，串口输出 `Counts:0`、`Target:10`、`Current:0` 和 `No encoder movement`。程序以初始 PWM 35 尝试驱动，300 ms 内未收到计数变化并停止。轴是否有物理转动待核对。 [现场测试程序](<../codes/MotorB_PositionTest/MotorB_PositionTest.ino>)
- 若轴有转动，复查编码器 5 V、共地和 D3/D11。若轴静止且驱动电源与使能正常，以受限的更高 PWM 复测起动或用短脉冲测起动阈值。B 的闭环位置响应仍待验证。


## 2026-11-11 Week 6 Motor B +10° 闭环复测

- 用户报告 Motor B 实际转动，串口显示 `Counts:28`、`Target:10`、`Current:6.75`。按暂用的 1494 counts/rev 换算，反馈角为 +6.75°，方向正确，距离目标 3.25°。
- 本次使用的增益、PWM 上限及停止状态待用户确认。若最后是 `Test time limit` 且反馈持续停在 6.75°，可保持 PWM 上限并小幅提高比例增益复测。 [现场测试程序](<../codes/MotorB_PositionTest/MotorB_PositionTest.ino>)
- 随后用户报告 `Counts:34`、`Current:8.19`。该反馈距 10° 目标 1.81°，进入首次单轴测试设定的 8–12° 范围。是否持续停稳、最终状态消息与本轮参数待确认。
- 用户确认最后显示 `Target reached`，参数为 `KP = 6.0f`、`MAX_PWM = 50`。Motor B 首次 +10° 单轴闭环进入设定的到位范围，记录反馈为 +8.19°。下一步将两路控制合并并验证双轴串口指令。


## 2026-11-11 Week 6 双轴闭环联调程序

- 新增双轴台架测试程序，沿用两路接线和各自试过的比例控制参数。A 使用 Kp=6.5、PWM 上限 100。B 使用 Kp=6.0、PWM 上限 50，暂按 1494 counts/rev 换算。程序接收两路目标角并以 115200 baud 返回两路反馈角，限制目标、行程、驱动时间，并在反馈异常时停机。 [双轴程序](<../codes/DualAxisPID/DualAxisPID.ino>)
- 已通过 UNO R4 WiFi 官方 Renesas 核心编译。桌面模拟通过 A 单动、B 单动、双轴、反向、手动停机、反馈故障、超时和 CSV 输出检查。双轴实物接线、同步动作、角度精度与 GUI 联通待验证。
- 下一步在脱开机构的台架上，从同一零位分别验证 `10,0`、`0,10` 和 `10,10`，每次单轴试验后先回 `0,0`。记录两路最终反馈，再接 Week 6 上位机代码。
- 经用户确认，将 `DualAxisPID.ino` 提交到项目私有仓库的 `lab/motor-b-calibrate` 分支。已从该分支及固定提交读取文件，与通过编译的本地源码逐字节比对一致。 [提交 d6658de](https://github.com/kliang04/medical-robotics-group2-arduino/commit/d6658de20efcbf1f58a94d1c0f68eb25aedffc12)


## 2026-11-11 Week 6 双轴程序现场单动检查

- 用户已将双轴程序上传到 Arduino。发送 `10,0` 后观察到 `8.00,0.00`，首次发送 `0,0` 后读数无变化。随后 B 单动试验的 A 列为 `0.00`。A 首次指令的反馈比 10° 目标低 2°，停稳状态和首次回零命令是否因超时锁定仍待确认。
- 发送 `0,10` 后观察到 `0.00,7.23`，随后发送 `0,0` 后为 `0.00,5.06`。B 反馈向零位下降，两个报告读数均在各自目标的 ±2° 范围之外。下一步先发 `s` 清除可能的锁定，再单独发 `0,0`，等停稳后记录 B 的转动和最终反馈。双轴同步动作仍待验证。 [现场程序 d6658de](https://github.com/kliang04/medical-robotics-group2-arduino/blob/d6658de20efcbf1f58a94d1c0f68eb25aedffc12/DualAxisPID/DualAxisPID.ino)


## 2026-11-16 Week 6 对话工作存档

- 已将 Fusion 总装 v3、修正版打印文件、切片和装配检查、Arduino 下载入口与 Lab 实测汇总到个人交接页。交接页保留最后记录的 `0.00,5.06` 回零反馈及后续指令。下一轮先复测 Motor B 回零，再验证双轴同时动作和上位机联通。 [项目交接记录](https://chatgpt.com/space/page_4534716340f481919e29091d33a4eef8)

## 2026-11-16 Week 7 齿轮齿条新版设计只读评审

- 用户确认以 pinion/rack 替代 belt，并要求先评审、不修改设计。检查对象为 Fusion 当前打开的 `Assembled Robot V3`，引用 `Top Plate V3`、`Bar V3`、`Motor Case V2`、`Rack` 和 `Pinion`。云端文件版本字段为 v1，文档在检查前已有未保存修改；本次未修改几何、参数、零件位置或执行保存。测量来自当前内存中的模型，不代表最后保存的云端文件。记录见 [当前几何检查](<Design Review-2026-11-16/current_design_inspection.json>)、[当前姿态交集检查](<Design Review-2026-11-16/current_pose_contacts.json>)。
- **Plate 减料候选：** 新版主板厚 5 mm，承载面 Z=74 mm，向下插接围边至 Z=64.5 mm，实际深 9.5 mm、壁厚 2.5 mm。围边为左侧长框与右侧两个角框，总恒截面积 2137.5 mm²。保持承载面及其上方结构不变，将围边缩短至 5 mm，理论减料 9618.75 mm³（9.62 cm³），约当前 plate 实体体积的 8.21%；精确减半至 4.75 mm 则约减少 10.15 cm³、8.67%。实际打印耗材和支撑变化须另行切片。缩短后抗摇摆、拔出保持力和实物配合未验证；建议先做配合试件，必要时增加可拆锁止。主板、电机孔周边和导轨安装区域暂不减薄。新版 Ø31 mm 电机通孔至左外边仅有 4.5 mm 平面余肉；导轨凸台孔为 Ø2.7 mm、深 12 mm，旧版孔深数据不适用。
- **优先核查齿轮轴向对齐及固定：** Pinion 齿宽 6 mm，世界 Z=83.10–89.10 mm；Rack 齿宽 8.75 mm，Z=85.75–94.50 mm。当前轴向重叠仅 3.35 mm，约为 pinion 齿宽的 56%。建议调整候选安装高度前先核查有效轴长、轴向锁止和周边间隙。Rack 节距约 4.7124 mm、齿面角约 20°，与 m≈1.5 相符；Pinion 标记 14 齿、外径 24 mm，参数大体相容，尚未证明实际啮合正确。
- **导向和齿条支承：** 两导轨为 8×8 mm，Bar 两端孔保留三角顶，直壁宽分别为 8.5 mm 和 10.5 mm，导向长度分别为 60 mm 和 20 mm。居中名义横向单边间隙分别 0.25 mm 和 1.25 mm；孔底与导轨底处于同一高度。较宽侧可能承担浮动导向功能，不能直接把两侧都收紧；需测试换向偏摆、抬升和全行程卡滞。Rack 长 140 mm，中央两 Ø3.4 mm 孔间距 12 mm，与横杆接合长度约 20 mm，两端各约 60 mm 悬伸。优先检查末端受力时挠曲，必要时加长支承或增设背部薄肋。
- **当前姿态交集：** 采用临时 BRep 副本在内存中做正体积交集，未改动原件；检测到 Pinion/Rack 约 4.36 mm³、Pololu 电机/笔架约 75.27 mm³、Bar/笔架约 0.17 mm³。齿轮交集需要结合啮合相位判断；笔架与电机交集横向范围接近 10 mm，超出 Ø3 mm 输出轴，应检查壳体/肩部避让及轴线对正。输出轴中心约 (0.300,6.798) mm，笔架轴孔中心约 (0.326,6.698) mm，轴线名义偏差约 0.103 mm。当前 Bar 与两根导轨未检出正体积交集，但名义贴面及打印公差仍需验证。
- **后续建议：** 先处理笔架配合和齿轮高度，再核查齿条支承及导向；完成全行程低速双向测试后再决定 plate 减料。更换传动后按 pinion 节圆重新建立 mm/count 换算并实测正反向回差。电机座可考虑可调且可锁紧的安装结构，避免靠过度压紧齿面消除背隙。参考 [KHK 齿条安装资料](https://khkgears.net/pdf/2025/gear-rack.pdf)、[ATLANTA 齿轮齿条误区说明](https://www.atlantadrives.com/myths.htm)。本次仅完成名义几何与当前姿态检查，没有进行全行程仿真、受力验证、切片对比或实物测试；上述优化均为待确认候选，未实施。

## 2026-11-16 Week 7 创建独立设计工作副本

- 按用户要求，将当前评审的设计复制到 Fusion 的 `Default Project / Medical Robot V3 Redone` 文件夹。新总装为 [Assembled Robot V3 Redone](https://mykcl3376.autodesk360.com/g/projects/202609301148369201/data/dXJuOmFkc2sud2lwcHJvZDpmcy5mb2xkZXI6Y28ubmE1WFhvT0RSX0tLaG5ndF85UTB5dw/dXJuOmFkc2sud2lwcHJvZDpkbS5saW5lYWdlOjh4N2gwZTNwU0QteEVCTUpkYWlyN2c)，已保存为 v2。该文件夹中同时创建了全部 11 个外部零件的独立副本，并将新总装的 13 个零件实例全部关联到这些副本。后续 CAD 修改仅在此文件夹的副本上进行，禁止改动原版。
- 保存后关闭并重新打开新总装进行核对：新旧完整依赖图的共享文件 ID 数为 0，所有零件引用均位于目标文件夹；13 个实例的几何、体积、位置及零件特征与原始内存快照一致，30 个装配约束健康且未抑制。替换引用触发的滑台位置重算已恢复，并在副本添加一个位置快照以保留原始姿态，因此总装时间线由 44 项变为 45 项，原有历史和约束保留。详见 [复制验证结果](<Independent Copy-2026-11-16/verification.json>)、[零件副本映射](<Independent Copy-2026-11-16/parts_copied.json>)、[保存后重开记录](<Independent Copy-2026-11-16/reopened.json>)。
- 原版 `Assembled Robot V3` 的前后快照一致，云端版本仍为 v1；原本已有的未保存状态保留，本次没有保存或改动原版。尚未实施 plate 插接深度减半或其他工程优化。下一步根据用户确认的优化范围修改独立副本，并验证配合、啮合及全行程表现。

## 2026-11-16 Week 7 副本 plate 插接深度减半

- 用户明确授权仅修改 `Medical Robot V3 Redone` 内的 plate，将插入底座部分深度减半，其他部分暂不修改。已将三段底部围边从 **9.5 mm 缩短为 4.75 mm**，端面由 Z=64.5 mm 上移至 Z=69.25 mm，承载面 Z=74 mm、5 mm 主板及上方结构保持不变。在副本 plate 时间线末尾添加 `Shorten base insertion to 4.75 mm` 切除特征，参数 `PlateInsertionDepth = 4.75 mm`，切除距离为 `9.5 mm - PlateInsertionDepth`；原有 19 个特征及参数保持不变。
- 临时 BRep 差集验证：新增材料为 0，移除材料严格位于 Z=64.5–69.25 mm，体积 **10153.125 mm³（10.15 cm³，约原 plate 实体体积的 8.67%）**。新 plate 仍为一个封闭实体，体积约 106976.4603 mm³，所有特征健康。此数值是 CAD 实体体积变化，实际耗材尚未切片核对。见 [plate 几何验证](<Plate Half Depth-2026-11-16/plate_verification.json>)。
- 已保存副本 `Top Plate V3` 为 **v2**，仅更新独立总装中该零件的引用，并保存 `Assembled Robot V3 Redone` 为 **v3**。关闭并重新打开两个文件后验证通过：其他 12 个零件实例的几何、位置、特征和引用版本不变，30 个装配约束健康且未抑制，总装时间线仍为 45 项；原版总装及原版 plate 均保持 v1，未执行原版写入。见 [总装验证](<Plate Half Depth-2026-11-16/assembly_verification.json>)、[重开验证](<Plate Half Depth-2026-11-16/reopened.json>)、[本次修改脚本](<Plate Half Depth-2026-11-16/edit_plate.py>)。
- 当前打开的是修改后的独立 plate 副本。其他优化未实施；下一步检查缩短后的实物插接稳定性及打印配合，继续遵守仅修改独立副本的约定。

## 2026-11-16 Week 7 副本 plate 插接深度调整为 5 mm

- 按用户最新要求，将 `Medical Robot V3 Redone` 中 plate 的现有 `PlateInsertionDepth` 参数从 4.75 mm 调整为 **5 mm**，并将特征名称更新为 `Base insertion depth 5 mm`。承载面仍为 Z=74 mm，围边底端变为 Z=69 mm；其余参数、特征数量和上方几何保持不变。
- 几何差集确认仅在 Z=69–69.25 mm 增加 534.375 mm³ 材料，没有其他材料被移除。新 plate 实体体积约 107510.8353 mm³，相比原始 9.5 mm 插接版仍减少 9618.75 mm³（约 9.62 cm³、8.21%）；实际打印耗材与配合仍待验证。见 [5 mm plate 验证](<Plate 5mm-2026-11-16/plate_verification.json>)。
- 已保存副本 plate 为 **v3**、独立总装为 **v4**，关闭并重新打开后验证通过。其余 12 个零件实例、总装位置、30 个装配约束和总装时间线保持不变；原版总装及原版 plate 未改动。见 [总装核对](<Plate 5mm-2026-11-16/assembly_verification.json>)、[保存后重开记录](<Plate 5mm-2026-11-16/reopened.json>)。后续以 5 mm 为当前插接深度，仅在独立副本中继续工作。

## 2026-11-16 Week 7 原 V3 文件列表显示异常核对

- 用户截图显示 Fusion 首页的 `Default Project / Medical Robot V3` 为空。现场复现后，仅点击该列表右上角“刷新”，加载完成后原文件夹重新显示 7 个文件：`Pinion`、`Rack`、`Redone+Bar`、`Bar V3`、`Assembled Robot V3`、`Top Plate V3`、`Motor Case V2`。确认这些文件仍位于原文件夹，空白显示是本次列表加载/刷新异常；未执行恢复、移动、删除或设计保存操作。
- 当前停留在已正常显示的原 V3 文件列表。继续以 `Medical Robot V3 Redone` 为后续修改位置；若再次出现空白，可先刷新列表核对。先前原版版本未改变的记录见 [5 mm 修改前后验证](<Plate 5mm-2026-11-16/plate_verification.json>)。

## 2026-11-16 Week 7 副本 pinion/rack 啮合只读评审

- 用户要求仅在独立副本检查啮合并给建议，暂不修改。检查当前打开的 `Assembled Robot V3 Redone`，云端版本 v4；文档检查前已有未保存状态。本次全部旋转、平移和布尔交集都作用于临时 BRep 副本，未修改实际零件、参数、装配位置或执行设计保存。完整装配快照前后一致，未保存状态保持不变。见 [当前啮合几何](<Rack Pinion Review-2026-11-16/current_mesh.json>)、[只读状态验证](<Rack Pinion Review-2026-11-16/unchanged.json>)。
- **齿形与相位：** 当前 pinion 有 14 齿、节圆直径参数 21 mm、齿顶直径 24 mm；rack 齿距约 4.712389 mm、齿侧约 20°，与 m1.5、20°齿形匹配。根据齿侧及齿厚推算 rack 节线 X≈−69.5 mm，到 pinion 中心 X=−80 mm 的距离约 10.5 mm，与节圆半径一致；未发现需要立即重画齿形或更换齿数的依据。当前姿态齿面正体积交集约 4.36325 mm³。临时 pinion 绕自身 Z 轴转 −2.568898°（等效 rack 沿 +Y 约 0.470775 mm）后，以 rack 位移=10.5×转角弧度的关系，跨一个齿距取 49 点检查，当前齿宽及完整齿宽两种情况下均未检出正体积交集。此为离散几何检查，不是连续运动、最小间隙、接触强度或实物验证。理论每转进给 65.97345 mm。见 [相位及一齿距抽样](<Rack Pinion Review-2026-11-16/mesh_sweep.json>)。
- **优先改善齿宽对齐：** Pinion Z=83.1–89.1 mm，齿宽 6 mm；rack Z=85.75–94.5 mm，齿宽 8.75 mm；当前仅重叠 3.35 mm（pinion 齿宽的 55.8%）。电机 Ø5 mm 输出轴 Z=79.1–89.1 mm，若单独抬 pinion 4.025 mm，轴向套合长度会由 6 mm 减至 1.975 mm，因此不建议直接抬现有 pinion。首选待验证候选是在 rack 与 Bar 接合面之间增加约 4 mm 的整块刚性垫块，使 rack 下移至 Z=81.75–90.5 mm，保持电机及 pinion 原位置，可覆盖完整 6 mm 齿宽，两侧余量约 1.35/1.40 mm。当前 rack 顶面与 Bar 底面同为 Z=94.5 mm，两 Ø3.4 mm 孔同轴、孔距 12 mm；垫块应覆盖原安装面并连接两孔，螺钉长度及有效锁紧长度需重新核定。垫块、加长螺钉及刚度尚未建模或验证，此方案未实施。
- **背隙与支承：** 从渐开线和齿厚推算，名义圆周总背隙约 0.075 mm；固定 rack 的临时相位抽样无穿透窗口约 0.40–0.45°，与理论 0.4093°相容，但不能据此认定实际打印背隙。建议保留可微调、可锁紧的安装距离，以同工艺短齿条试件确定实物间隙，避免强压至零背隙。Rack 长 140 mm、中央支承约 20 mm，两端各约 60 mm 悬伸，宜评估随 rack 运动的背筋/背板；导向宽孔可能是浮动端，应控制影响啮合距离的摆动而避免两侧同时过约束。当前 rack 推算齿顶高约 1.2 mm，不能为增加啮合而随意补至标准 1.5 mm。参考 [KHK 齿条安装及起动注意事项，印刷页221–222](https://khkgears.net/pdf/2025/gear-rack.pdf)。
- **行程抽样与限制：** 在当前笔高度下，将 Rack、Bar、Pololu 电机、笔架和笔作为移动组，按理想齿轮关系在相对当前姿态 −65 至 +65 mm、每 5 mm 一个位置做瞬态检查；原高度与 rack 下移 4 mm 两种候选共 54 个位置。下移候选未新增 rack 本体与其他固定件的正体积碰撞，但未包含新垫块/螺钉几何及连续运动。两种高度均在 −45 mm 等位置出现 Pen/Plate 碰撞，在 +50 mm 等位置出现 Bar/Plate 碰撞；这不是精确碰撞起点或已验证可用行程，应先进行连续行程、笔升降状态及限位校核，不能把 140 mm 齿条长度直接作为有效行程。见 [行程与避让抽样](<Rack Pinion Review-2026-11-16/travel_clearance.json>)。
- 下一步建议顺序：确认初始啮合相位与运动比例；评估约 4 mm rack 安装垫块和紧固件；验证全行程避让、背隙及限位，再决定支承和导向优化。本轮所有方案均为建议，尚未修改 CAD。

## 2026-11-16 Week 7 副本啮合相位对正及 4 mm rack 垫块

- 用户授权仅在 `Medical Robot V3 Redone` 副本中对正啮合相位，在 rack 与 Bar 之间加入 4 mm 垫块，并检查干涉；原版及其他部分不得改动。已保存独立总装 `Assembled Robot V3 Redone` 为 **v5**、副本 `Pinion` 为 **v2**，新增独立零件 `Rack Bar Spacer 4mm` **v1**。关闭并重新打开总装后验证通过，全部外部引用仍位于副本文件夹；原 V3 文件夹 7 个文件的 ID、位置及版本与修改前一致。详见 [保存后重开核对](<Rack Spacer-2026-11-16/reopened.json>)。
- **相位修改：** 新增 `RackMeshPhase = -2.568898320306°`，在原 D 形轴孔切除特征之前旋转外齿实体，再使用原孔草图切孔。双向布尔差集确认 D 孔区域完全不变、外齿与原齿形刚性旋转后的结果完全一致，体积保持约 1894.51828 mm³；所有齿轮特征健康。Pinion、EMG30 的装配位置与轴向套合长度保持不变，原位齿轮/电机实体交集为 0。这是副本 pinion 外齿相对轴孔的几何更新，并非旋转整个 D 孔。见 [齿轮几何核对](<Rack Spacer-2026-11-16/pinion_verification.json>)。
- **垫块与高度：** 新垫块为 **14.625 × 20 × 4 mm**，带两个 **Ø3.4 mm** 通孔，孔距 **12 mm**；实体体积约 **1097.36638 mm³**。通过原 rack–Bar 装配偏置参数 `d29 = -4 mm` 将 rack 下移恰好 4 mm，新增一个 spacer–rack 刚性连接；孔轴与 rack、Bar 两孔同轴，上下接触面名义间隙为 0。Rack 的 Z 范围由 85.75–94.50 mm 变为 81.75–90.50 mm，覆盖 pinion 完整 **6 mm** 齿宽。其他 12 个既有实例的位置不变；除 pinion 外所有既有零件的几何、特征、引用版本保持不变，plate 插接深度仍为 5 mm。原有 30 个装配约束健康且未抑制；最终总装为 14 个实例、15 个实体，时间线 47 项。见 [既有零件核对](<Rack Spacer-2026-11-16/existing_components_verification.json>)、[垫块尺寸](<Rack Spacer-2026-11-16/spacer_created.json>)。
- **干涉结果：** 修改前 pinion/rack 正体积交集约 4.36325 mm³，修改后未检出交集；垫块与全装其他零件未检出正体积干涉。全装原位两两检查仍保留两项既有干涉：Pololu 电机/笔架约 **75.26818 mm³**、Bar/笔架约 **0.17013 mm³**，均与修改前一致，按用户范围未处理。见 [原位干涉及孔位检查](<Rack Spacer-2026-11-16/static_verification.json>)。
- **运动抽样：** 使用临时 BRep 副本，将已修相位的 pinion 按 `theta = dy / 10.5` 与 rack 配合运动，跨一个齿距取 49 点，最大齿轮/齿条交集为 0。将新垫块加入 rack、Bar、电机、笔架、笔的移动组，在相对当前姿态 ±65 mm 范围每 5 mm 抽样，未发现垫块碰撞；仍在 −45 至 −60 mm 样点出现 Pen/Plate 碰撞、−65 mm 及 +50 至 +65 mm 样点出现 Bar/Plate 碰撞。D 轴实际随齿轮转动，轴孔配合仅按原位实体检查；未将固定电机模型的 D 轴误作运动碰撞。见 [运动抽样](<Rack Spacer-2026-11-16/motion_verification.json>)。
- **待验证与下一步：** 本次已完成名义 CAD 几何和离散运动姿态检查，未验证连续全行程、打印公差、承载刚度和实物背隙。未新增螺钉模型；装配前需重新核定增加 4 mm 后的螺钉长度、螺母/有效啮合长度及紧固方式。后续在用户授权后处理既有笔架配合与行程限位，原版继续保持不动。[本次修改脚本](<Rack Spacer-2026-11-16/apply_change.py>)、[验证脚本](<Rack Spacer-2026-11-16/verify_result.py>)。

## 2026-11-17 Week 7 找回旧版导轨通槽优化

- 按用户要求找回 11 月 11 日 `Redone Bar` 的导轨通槽修改记录及本地文件。两端原带三角顶、宽 8.5/10.5 mm 的开口统一为 **8.5 × 8.5 mm 矩形贯通孔**，按 8 × 8 mm 导轨的装配轴线居中，四侧名义间隙均为 0.25 mm；左右贯通长度分别为 30/20 mm。[可编辑 F3D](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/Redone_Bar_Matched_Rectangular_Rail_Openings.f3d>)、[打印 STL](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/Redone_Bar_Rectangular_Rail_Openings_Print.stl>)、[独立尺寸核对](<../CAD_Models/redone/MotionClearanceRevision-2026-11-11/independent_stl_dimensional_validation.json>)均仍存在。旧版当时原位导轨干涉数为 0，实物滑动配合未验证。
- 与 11 月 16 日的 V3 检查记录对照：新版 `Bar V3` 仍为三角顶、直壁宽 8.5/10.5 mm，导向长度 60/20 mm；此前矩形孔优化未沿用到该次检查的 V3 副本。此次仅检索历史文件及记录，没有打开或修改 CAD。若后续获授权，应将通槽优化适配到现有 `Medical Robot V3 Redone` 的 `Bar V3`，保留新版齿条安装及其他结构，不直接用旧版横杆替换。

## 2026-11-17 Week 7 将矩形导轨槽优化应用到 V3 副本

- 用户授权把当前三角顶导轨槽改成上次的矩形槽。仅修改 `Medical Robot V3 Redone` 中的 `Bar V3`，两孔均为 **8.5 × 8.5 mm**，按当前总装两根 **8 × 8 mm** 导轨轴线居中，左右及上下名义间隙均为 **0.25 mm**。保持新版左侧 **60 mm**、右侧 **20 mm** 贯通长度；Bar 局部左孔X范围−95.25～−86.75 mm、右孔86.75～95.25 mm，两孔Z范围96.5～105.0 mm。槽下壁厚由2.5变为2.25 mm，横杆装配位置不变。
- 在副本原有21个拉伸特征之后追加两处填补、两处矩形切除及原V槽恢复特征；原参数表达式保持不变。右孔与原底面V槽交叠的0.0625 mm³空腔已保留，未封堵。独立临时BRep构建的预期形状与最终实体双向差集为0，槽范围以外几何变化为0；新增材料2144.9375 mm³、移除170 mm³，净增加1974.9375 mm³，实体体积62578.209572 mm³，外包尺寸与原版一致。两孔各四壁的面积和全长空腔检查通过，所有零件特征健康。见 [零件几何验证](<Rectangular Rail Slots-2026-11-17/part_verification.json>)。
- 原装配约束25/26/27引用了被替换的旧槽底及侧面。尝试回滚时间线重新绑定旧面时，Fusion两次崩溃；均从已保存的总装v5和横杆副本v2恢复，未保存失败的装配状态。最终仅重建这三条槽相关约束：两条底部偏置为 **0.25 mm**（新参数d39/d40），侧面平行为 **0°**（d41）。其余27条约束保留；全部30条约束健康且未抑制，原spacer–rack刚性连接保持有效。原有14个实例的位置全部与修改前一致；除Bar外的13个实例几何、特征及引用版本均未改变。Plate仍为5 mm插接深度，rack仍下移4 mm，pinion相位及spacer保持原状态。见 [总装位置、间隙与约束验证](<Rectangular Rail Slots-2026-11-17/assembly_verification.json>)。
- 当前姿态下横杆与两根导轨没有正体积干涉，未产生新的横杆/其他零件干涉；原有Bar/笔架约0.17013 mm³交集保留。临时BRep在相对当前位置 **−65～+65 mm、每5 mm** 的27个位置抽样，对比原横杆与固定件的交集，未发现新增或加重的碰撞；原先行程端部Bar/Plate碰撞仍存在，本次未扩大处理范围。见 [移动抽样记录](<Rectangular Rail Slots-2026-11-17/motion_verification.json>)。
- 已保存横杆副本为 **Bar V3 v2**、总装为 **Assembled Robot V3 Redone v6**，重新计算及保存后重开验证通过，总装无未保存修改、时间线仍47项，全部外部引用仍在副本文件夹；原V3文件夹的文件位置及版本与本次开始前一致。见 [重开验证](<Rectangular Rail Slots-2026-11-17/reopened.json>)。本地可编辑文件：[Bar V3矩形槽 F3D](<Rectangular Rail Slots-2026-11-17/Bar_V3_Rectangular_Rail_Slots.f3d>)；打印网格：[STL](<Rectangular Rail Slots-2026-11-17/Bar_V3_Rectangular_Rail_Slots.stl>)。独立STL检查为单一封闭连通网格，无开口边、非流形边、绕序冲突、退化或重复三角形；矩形槽尺寸与贯通长度正确，网格体积与CAD相差约0.00693%。见 [网格验证](<Rectangular Rail Slots-2026-11-17/mesh_validation.json>)。
- 待验证与下一步：名义CAD间隙和离散运动检查不替代实物滑动、平行度及全行程测试。矩形顶面改变打印桥接条件，正式打印前应结合实际朝向复核切片；先试装两根导轨，检查卡滞和晃动。原版保持不动，后续仍仅在独立副本工作。[本次脚本](<Rectangular Rail Slots-2026-11-17/revise_bar_v3.py>)中已禁用触发问题的旧约束回绑入口；历史`last_error.json`为已恢复的中间尝试，应以最终验证及重开结果为准。

## 2026-11-17 Week 7 后续优化优先级评审

- 用户询问还需优化哪些部分；本轮只复核已保存的验证记录并提出建议，未操作或修改 Fusion CAD。副本当前完成状态为总装 v6、Bar v2；矩形导轨槽、5 mm plate 插接深度、齿轮相位及 4 mm rack 垫块沿用已验证结果。[副本完成记录](<Rectangular Rail Slots-2026-11-17/completion.json>)。
- 建议优先核查笔架配合：Pololu 电机/笔架约 75.27 mm³、Bar/笔架约 0.17 mm³ 的既有实体交集仍未处理；先辨明轴孔同轴度、壳体/肩部避让及预期接触，不能仅凭交集体积认定实物卡死或直接扩大轴孔。[原位干涉证据](<Rack Spacer-2026-11-16/static_verification.json>)。
- 第二优先级为全行程及限位：既有抽样在相对当前姿态 −45 mm 等位置出现笔/plate 碰撞，在 +50 mm 等位置出现 Bar/plate 碰撞。需覆盖抬笔/落笔状态并加密或连续检查，再确定机械限位、回零及软件限位；这些抽样位置不是精确可用行程边界。[运动抽样](<Rack Spacer-2026-11-16/motion_verification.json>)。
- 后续按实测决定改形：验证 8.5×8.5 mm 槽与 8×8 mm 导轨的全程滑动及晃动；检查 140 mm rack、约 20 mm 中央支承和每端约 60 mm 悬伸的受力变形，必要时评估加长支承/背筋；核定增加 4 mm 垫块后的螺钉有效啮合及 pinion 轴向固定。啮合需保留合适间隙并测量换向回差，不能强压齿面消除间隙，参考 [KHK 齿条安装及运行检查](https://khkgears.net/pdf/2025/gear-rack.pdf)。最后按节圆直径 21 mm 得到理论每转行程约 65.97 mm，结合实际输出轴每转计数重新标定 mm/count。实物刚度、打印公差和定位重复性仍未验证；以上均为建议，尚未获准实施新的几何修改。

## 2026-11-17 Week 7 副本笔架与 Pololu 电机配合修正

- 用户授权从优化第1项开始。仅在 `Medical Robot V3 Redone` 修正笔架配合，已保存 **Pen Holder V2 v2**、**Assembled Robot V3 Redone v7**。原 V3 文件夹7个文件的位置、ID及版本不变；副本全部引用仍在独立副本文件夹。保存、关闭重开及重算验证通过，最终无未保存改动。[完成记录](<Pen Holder Fit-2026-11-17/completion.json>)、[重开快照](<Pen Holder Fit-2026-11-17/reopened.json>)。
- **原因与修改：** 旧D面/边线零偏置约束使孔轴偏离电机轴约 **0.103329 mm**；笔架下方Ø9.98 mm凸台原底面世界Z103.25，伸入电机壳体与轴肩。保留原D孔截面、50 mm两孔中心距、夹笔结构及所有原参数，仅追加一次局部切除，将下凸台缩短 **2.75 mm**，底面升至 **Z106.0 mm**（零件局部最大Z15.25）。距模型轴肩顶Z105.47名义间隙 **0.53 mm**；完整D面从105.75至114.70，保留 **8.7 mm**有效接合，轴端倒角另计。移除196.263078 mm³，最终体积9572.073070 mm³；与预期形状双向差集为0，凸台以外变化为0。[零件验证](<Pen Holder Fit-2026-11-17/part_verification.json>)。
- **装配：** 仅替换旧约束32/33，使用Ø9.98凸台外圆与Ø3输出轴同轴约束 `d42=0 mm`，以及D面方向角 `d43=0 deg`；保留原轴向基准和笔连接约束。笔架与笔共同平移世界 **X−0.0260175、Y+0.1000000、Z0 mm**，50 mm臂长与笔尖高度不变；另外12个实例的完整位姿矩阵、几何版本和特征保持基线。全部30个装配约束健康且未抑制；轴线偏差小于1e−5 mm，D平面名义间隙0.1 mm。新增一次位置快照后总时间线48项，重算仍通过。[总装验证](<Pen Holder Fit-2026-11-17/assembly_verification.json>)。
- **干涉与独立核对：** 原电机/笔架约75.27 mm³、Bar/笔架约0.17 mm³交集均消除；全装配当前姿态两两检查未检出正体积交集，落地笔架与已检查候选的形状差集为0。临时BRep将笔架绕电机轴0–360°、每5°共73点旋转，对Bar及截去输出轴的静止电机壳体检查均无穿透；未包括笔的旋转、组合直线行程或连续运动。[静态验证](<Pen Holder Fit-2026-11-17/static_verification.json>)、[候选及旋转抽样](<Pen Holder Fit-2026-11-17/candidate.json>)。独立STL审核为单一封闭连通网格、2346三角形，无开放边、非流形边、绕序冲突、重复或退化面；网格与CAD体积差约−0.022%，D孔与凸台关键尺寸通过。[网格验证](<Pen Holder Fit-2026-11-17/mesh_validation.json>)。
- **过程中恢复及限制：** 首次角度设置导致180°翻转和自由装配组漂移，未保存该状态；改为0°、恢复基线并捕获位置后验证稳定。自动审批曾依据中间漂移记录拦下保存，随后新增重算后的逐件矩阵/版本证据通过复核，再获准保存。[保存前独立比对证据](<Pen Holder Fit-2026-11-17/ready_to_save.json>)。重开后的 `computeAll` 会设置修改标志，验证通过后仅丢弃该验证重算标志并再次干净重开，未新增无意义版本；历史 `last_error.json` 与 `constraint_diagnosis.json` 不是最终状态。D孔实际回差、轴向防脱及打印配合仍待试装；主臂底面与Bar原有零间隙支承接触保留，未验证摩擦/磨损。下一步仍是完整工作空间及限位核查，本次未扩大修改范围。
- 本地文件：[修改前备份](<Pen Holder Fit-2026-11-17/Pen_Holder_V2_Before.f3d>)、[修正后F3D](<Pen Holder Fit-2026-11-17/Pen_Holder_V2_Fit.f3d>)、[打印STL](<Pen Holder Fit-2026-11-17/Pen_Holder_V2_Fit.stl>)、[实施与验证脚本](<Pen Holder Fit-2026-11-17/revise_holder.py>)。

## 2026-11-17 Week 7 副本组合工作空间与限位候选检查

- 用户授权继续第2项，只检查完整行程和限位候选，暂不修改结构；并确认**没有自动抬笔，靠手动调笔**。对保存的 `Assembled Robot V3 Redone v7` 做只读检查：CAD快照逐项一致、未保存修改为false、原版文件位置/ID/版本不变，没有修改几何、实例位置、约束、参数或控制代码。[完成核对](<Workspace Review-2026-11-17/completion.json>)。
- **坐标和采样：** 以v7当前保存姿态为 `s=0、θ=0`，s沿世界+Y，θ绕世界+Z逆时针，当前臂指向−Y。笔中心运动学为 `x=0.3+50 sinθ`、`y=6.797774795+s−50 cosθ`，单位mm。模型笔尖Z=0，整支笔高134 mm。临时BRep分别检查161个1 mm直线样点、361个1°旋转样点，再检查 **1971个5 mm×5°组合位置**；部分清/碰变化边界二分至≤0.005 mm或°括区间，正体积交集判据0.001 mm³。这是数值搜索分辨率，不是制造或测量精度。[扫描脚本](<Workspace Review-2026-11-17/check_workspace.py>)、[细化边界](<Workspace Review-2026-11-17/boundaries.json>)。
- **关键碰撞：** 滑架本体与plate的端部碰撞约为 **s=−63.60、+49.40 mm**；但θ=0时笔/plate在负向约 **s=−41.80 mm** 已相交。因此不能把滑架本体范围直接当整机行程。笔/Bar的角度碰撞从约 **±72.90°** 开始，与s无关；另一侧角域有部分不碰姿态，但从当前姿态转过去会穿过内部碰撞带，不能直接用于连续运动。某些越过边框后的孤立姿态也重新没有交集，不能以最小/最大无碰样点定义可用区间。
- **齿条和导向独立条件：** Rack v1实际带齿根范围约Y[−60.736225,74.931775]mm。采用“pinion整个R12外圆Y包络处于带齿根范围”这一保守规则，得到 **s∈[−62.431775,+49.236225] mm**；它是保守保持齿端覆盖的条件，不是实际脱啮临界。左侧60 mm导槽保持全长导轨支承约为s∈[−77.097778,+62.902222]mm。副本pinion既有相位不重复叠加，运动增量为s/10.5 rad；只拆分会随转的电机输出轴，静止电机壳体仍参与碰撞检查。[检查定义](<Workspace Review-2026-11-17/setup.json>)。
- **初期调试候选：s∈[−38,+44] mm，θ∈[−55,+55]°。** 该矩形域同时满足保守齿端覆盖和导轨支承条件，域内368个粗网格样点通过；此外用最小距离与半区间平移上界、导轨相对扫掠棱柱、整笔角度/高度包络、笔架分层包络及齿轮非啮合配对，检查整个参数矩形。32组直线配对、52组旋转包络配对、11组齿轮非啮合配对通过；笔架径向上界60.48289<60.5 mm，包含性差集为0；两根导轨保留0.25 mm名义间隙，笔的保守包络对plate/右侧支座间距下界约3.74 mm。笔架/Bar原有支承面仍为零间距、零正体积交集，未据此宣称无摩擦。[保守域证明](<Workspace Review-2026-11-17/conservative_domain.json>)、[建议域数据](<Workspace Review-2026-11-17/recommended_domain.json>)。
- **手动抬笔与待验证事项：** 将笔单独上移5/10 mm的敏感性检查中，s=−45、θ=0的笔/plate交集仍约108.44 mm³；s=0、θ=90°的笔/Bar交集仍约725.63 mm³。小幅抬笔只抬起笔尖，笔杆依然穿过障碍高度。候选域的r5整笔包络额外覆盖h∈[0,10]mm，不代表已定义抬笔行程或控制功能。连续齿面接触、打印偏差、回差、支承摩擦、未建模螺钉/线缆及实际停止距离仍未验证。现有[双轴程序](<../codes/DualAxisPID/DualAxisPID.ino>)以开机位置为零并支持手动清零，没有实体回零/限位流程；**CAD零位不能直接当作Arduino启动零位**。下一步先确定可重复的实体参考位、开关和挡块的安装，再通过低速测试确定停止余量后落地软件限位。软限位依赖已知机器坐标这一原则可参考[Grbl官方配置说明](https://github.com/gnea/grbl/wiki/Grbl-v1.1-Configuration#20---soft-limits-boolean)。
- 已生成并视觉核对[配置空间图PNG](<Workspace Review-2026-11-17/configuration_space_v7.png>)、[PDF](<Workspace Review-2026-11-17/configuration_space_v7.pdf>)及[逐点CSV](<Workspace Review-2026-11-17/configuration_samples.csv>)。图明确区分离散样点与蓝框保守包络域，不将其表述为实物全机构安全认证；1971点完整性、分类、边界分辨率和输入哈希经[独立核验](<Workspace Review-2026-11-17/plot_verification.json>)。

## 2026-11-17 Week 7 运动限制关系演示

- 按用户要求制作简化俯视动画，解释 Bar 位移与笔臂转角如何共同决定笔杆位置。三个案例与上述 v7 检查数据一致：s=−45 mm、θ=0° 时笔/前框碰撞；同一位移、θ=55° 时该姿态无干涉；s=0、θ=80° 时笔/Bar碰撞。第二例明确位于初期统一建议范围之外，不据此扩展推荐限位。
- 动画位于本对话可视化目录的 `robot-motion-limits.html`，只展示主导碰撞关系，保留50 mm臂长、Ø10 mm笔杆和已核对的前框边界；不是完整CAD碰撞计算或控制指令。已核对三种场景切换、播放过程及桌面浅色/手机深色布局，无脚本错误。本次未改CAD或控制程序；实物回零、停止余量和安装方案仍待后续验证。[依据](<Workspace Review-2026-11-17/setup.json>)。

## 2026-11-17 Week 7 副本手动零位与初测范围

- 用户决定暂不加限位/回零开关，授权仅在副本确定方便手动对齐的零位和低速初测范围。沿用已检查的总装v7姿态作为s=0、θ=0，不移动已有零件或改变啮合相位。独立副本已保存为 **Assembled Robot V3 Redone v8**；新增外部参考组件 **Manual Zero Guide - REFERENCE ONLY v1**，同属`Medical Robot V3 Redone`，只有3个参考草图、6个参数、0实体，另有命名俯视图`Manual zero - front gap 63.60 mm`。不需打印，不是实体限位件。[完成记录](<Manual Zero-2026-11-17/completion.json>)、[标注图](<Manual Zero-2026-11-17/manual_zero_top.png>)。
- **手动基准：** 左前导轨座内端面Y=−86.5到Bar左套筒前端面Y=−22.902225的名义间距 **63.597775 mm（操作标注63.60 mm）**；后侧间距 **49.402225 mm（49.40 mm）**交叉核对。可在X≈−97、Z≈96 mm的实心边量取；两点均经最新面轮廓复核，避开导轨槽。笔架长边平行导轨、笔指向前方−Y；电机与笔轴所在直线X=0.3 mm。两条拟用细墨线分别位于笔架顶面Z121.25、X0.3、Y13.797775～15.297775，以及Bar中央台顶面Z109.25、X0.3、Y18.797775～20.797775；均位于实心顶面、避开孔与运动接触面。参考草图抬高0.05 mm用于显示，未刻槽或切削。[零位定义](<Manual Zero-2026-11-17/manual_zero_definition.json>)、[最新面数据](<Manual Zero-2026-11-17/inspection.json>)。
- **初测位置域：s∈[−5,+5] mm，θ∈[−5,+5]°。** 它完全包含于前轮验证的s[−38,+44]、θ±55°域中；既有实体和位姿未变，因此沿用该几何证据，无需重复全域扫描。先逐轴小段测试，核对实际方向和位移后再做组合运动。本次没有设定或验证实际速度，也没有在固件中实施这组位置限值。
- **控制边界：** 现有`DualAxisPID`仍是注释要求脱开机构的输出轴角度台架程序，没有速度设定/缓启动；PWM上限不等于mm/s或deg/s，1秒超时含150 ms到位保持。手动对齐后需保持实物静止，分别发送s再z；z只清本次编码器参考，0,0是运动指令，不是找零。1 mm对应pinion约5.45674°，但新版装配的方向和实测mm/count仍需标定。此次未修改/上传代码，未运行电机。详见[手动零位与初测说明](<Manual Zero-2026-11-17/手动零位与初测说明.txt>)。
- **保存与原版保护：** 保存前、保存后及关闭重开均核对14个既有实例的完整快照、30条原约束及原参数，全部一致；12个原有外部引用版本不变。按原零件映射、原装配及原V3文件夹成员共同建立 **13个原文件** 的当前基准（含其他文件夹的引用），ID、位置与版本未改变。新参考层重开后的草图线端点、文字、参数、平面位置、grounded状态和恒等位姿与保存前签名一致；最终无未保存改动。[重开核对](<Manual Zero-2026-11-17/reopened_verification.json>)、[参考签名](<Manual Zero-2026-11-17/reference_signature_reopened.json>)。中途临时新文件DataFile检查及不存在命名视图查询引发的异常均已修复；首次参考事务已回滚并干净重开v7，历史last_error不代表最终状态。
- 下一步为实物验证手动对齐重复性，并在单独授权的控制程序调试中标定方向/比例、实现可测的低速与停止行为，再连接整机测试；打印偏差、回差、支承摩擦和实际停止距离仍待验证。[实施脚本](<Manual Zero-2026-11-17/manual_zero.py>)。

## 2026-11-17 Week 7 当前 CAD 进度上传 GitHub

- 按用户要求，将目前 V3 Redone 修改、验证记录、手动零位说明和运动演示上传到既有私有仓库 `kliang04/medical-robotics-group2-arduino` 的独立分支 [cad/v3-redone-progress-2026-11-17](https://github.com/kliang04/medical-robotics-group2-arduino/tree/cad/v3-redone-progress-2026-11-17)。主体归档提交为 [e2991fd](https://github.com/kliang04/medical-robotics-group2-arduino/commit/e2991fdedecf7df01eee9b3598b3dfc6f76692cc)，已通过远程分支 SHA 及 GitHub 文件读取确认上传成功。分支基于现有 `lab/motor-b-calibrate`；未修改五个 Arduino 程序，未合并 main，也未改变本地 `codes/` 工作副本。
- 导出保存的 **Assembled Robot V3 Redone v8**：[完整 F3Z](<../CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/Assembled_Robot_V3_Redone_v8.f3z>)（6,722,044 bytes）含总装与全部13个外部引用，共14个F3D；同时提供 [STEP](<../CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/Assembled_Robot_V3_Redone_v8.step>)（6,991,104 bytes）。所有云端文件ID和版本与当前v8快照一致，F3Z外层CRC通过、嵌入文档存在且目录可读；嵌入F3D专有压缩内容未解码，归档尚未重新导入验证。[版本及SHA-256清单](<../CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/archive_manifest.json>)、[导出核对](<GitHub Sync-2026-11-17/archive_validation.json>)。早期API导出只生成了根文档F3D，完整F3Z随后通过Fusion原生云端导出取得；该中间产物未上传。
- 本次只读导出副本并整理资料，未修改CAD几何或原版设计。上传前已逐个核对162份CAD/进度文件的源文件、打包文件与Git暂存对象SHA-256，README最新入口全部有效；历史日志仍保留指向仓库外课件、切片及原 `codes/` 路径的链接，并在首页说明。缓存和无关课程资料不上传。运动演示另存为可下载浏览器打开的 [独立HTML](<Workspace Review-2026-11-17/motion-limits-demo.html>)。
- 待验证状态保持不变：手动零位的实物重复性、打印配合、方向/比例标定、实际低速及停止行为尚未确认；s±5 mm、θ±5°是初测位置范围，未写入固件。下一步继续按前一条记录进行实物与控制验证，GitHub归档不代表完成实物验收。
