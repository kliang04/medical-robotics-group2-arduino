# Medical Robot：V3 Redone 进度与交接

截至 2026-11-17（Week 7），Fusion 独立副本 **Assembled Robot V3 Redone v8** 已保存并关闭重开核对。所有本轮 CAD 修改均在 `Medical Robot V3 Redone` 中完成；原设计的 13 个源文件 ID、所在文件夹和版本均与本轮基准一致。完整过程见 [项目进展记录](<Project Progress/Progress Log.md>)。

## 从这里查看

| 内容 | 入口 |
| --- | --- |
| 最新 v8 完成状态 | [Manual Zero / completion.json](<Project Progress/Manual Zero-2026-11-17/completion.json>) |
| 保存后重开与原件保护核对 | [reopened_verification.json](<Project Progress/Manual Zero-2026-11-17/reopened_verification.json>) |
| 手动零位与初测操作边界 | [中文说明](<Project Progress/Manual Zero-2026-11-17/手动零位与初测说明.txt>)、[俯视标注](<Project Progress/Manual Zero-2026-11-17/manual_zero_top.png>) |
| 工作空间检查 | [配置空间图](<Project Progress/Workspace Review-2026-11-17/configuration_space_v7.png>)、[保守域检查](<Project Progress/Workspace Review-2026-11-17/conservative_domain.json>) |
| 完整 v8 CAD 导出 | [F3Z 可编辑总装](<CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/Assembled_Robot_V3_Redone_v8.f3z>)、[STEP 几何模型](<CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/Assembled_Robot_V3_Redone_v8.step>)、[版本与 SHA-256 清单](<CAD_Models/redone/Medical-Robot-V3-Redone/2026-11-17/archive_manifest.json>) |
| 运动限制演示 | [交互动画](<Project Progress/Workspace Review-2026-11-17/motion-limits-demo.html>)（下载后在浏览器打开） |
| 本次进度材料复制核对 | [packaging_manifest.json](<packaging_manifest.json>)；记录从项目目录复制的文件大小与 SHA-256 |

日期目录保留了过程诊断、尝试和恢复记录。**判断最终结果请先看对应阶段的 `completion.json` 与 `reopened*.json`**，再看它们引用的几何、网格和原件核对。`last_error.json`、中间姿态和未保存快照不代表最终状态。较早日期的完成结果也只对应当时的版本。

## 已完成的设计修改

- 已使用 rack and pinion 传动，并建立所有外部引用独立的副本。
- Plate 插入底座深度由 9.5 mm 改为 **5 mm**；保持原支承高度和 5 mm 主板厚度。
- Pinion 外齿相位调整约 −2.568898°，保留原 D 孔；Rack 与 Bar 之间增加 **4 mm 刚性垫块**，恢复 6 mm 齿宽重叠。
- Bar V3 两端导轨通槽改为 **8.5 × 8.5 mm 矩形**；新版左右贯通长度为 60/20 mm。
- 笔架下凸台缩短 **2.75 mm**，修正与电机输出轴的同轴配合；保留 50 mm 臂长和原笔尖高度。保存姿态的全装配检查未检出正体积干涉。
- v8 新增 `Manual Zero Guide - REFERENCE ONLY v1`：3 个参考草图、6 个参数、0 个实体；不需打印。14 个既有实例的几何和位姿、30 条既有约束及 12 个原有外部引用版本均保持不变。

## 手动零位与初测范围

以 v7/v8 保存姿态定义 `s=0`、`θ=0`。左前导轨座内端面到 Bar 左套筒前端面的名义间距为 **63.60 mm**，后侧间距 **49.40 mm** 用于交叉核对。笔臂长边平行导轨，笔朝向前方（世界 −Y）。具体量取位置和参考墨线见上方中文说明及标注图。

初测位置范围为 **s ∈ [−5,+5] mm、θ ∈ [−5,+5]°**。先逐轴小段核对方向与位移，再考虑组合运动；这组范围尚未写入固件，也没有测定实际低速或停止距离。模型中没有自动抬笔或限位/回零开关，笔高由人工调整。CAD 零位不能直接视为 Arduino 开机零位。

工作空间材料包含 1971 个离散组合样点，以及在给定几何假设下对 `s ∈ [−38,+44] mm、θ ∈ [−55,+55]°` 的保守实体包络检查。它不是实物全机构安全认证，也不是当前初测授权范围。连续齿面接触、打印偏差、传动回差、支承摩擦、轴向防脱、未建模螺钉/线缆和实际停止距离仍待验证。

## 控制代码与文件组织

`MotorA_Calibrate/`、`MotorB_Calibrate/`、`MotorB_PositionTest/`、`DualAxisPID/` 和 `PID/` 按已有 **`lab/motor-b-calibrate` 实验分支**保留，本次 CAD 进度整理未修改其代码。现有 `DualAxisPID` 是注释要求脱开机构的输出轴角度台架程序，没有速度设定或缓启动；PWM 上限不能当作 mm/s 或 °/s。新版机构的方向、mm/count、低速和停止行为需要单独标定与验证后再连接整机测试。

`Project Progress/` 保留 2026-11-16 至 2026-11-17 的检查、修改和保存证据。`CAD_Models/redone/MotionClearanceRevision-2026-11-11/` 是旧版矩形槽的追溯材料及脚本依赖，**不是当前 v8 总装**。其中旧 Bar 的左侧槽长为 30 mm，与 V3 的 60 mm 不同。Fusion 脚本依赖 `adsk`、云端文件 ID 和特定运行状态；阅读脚本不需要运行，不能将历史修改脚本直接当作通用导入工具执行。

完整项目进展记录保留历史原文，因此部分早期链接指向本仓库未收录的课件、切片、旧 CAD 或原项目 `codes/` 路径。仓库中的代码位于根目录对应文件夹；缺失历史材料不会影响上述最新结果入口或已保留的相对脚本依赖。缓存（`__pycache__`、`.mplconfig`、`.pyc`）和本地Git工作副本未纳入上传；`GitHub Sync`中只收录本轮导出与核对证据。

完整F3Z由Fusion原生云端导出，包含v8总装及13个外部引用，共14个F3D文档。归档外层CRC、文件存在性、云端ID与版本清单已核对；未重新导入归档做第二次建模验证。`export_result.json`记录早期API尝试只能导出STEP的中间结果，最终完整归档以`archive_manifest.json`为准。STEP用于通用几何查看，不能替代包含参考草图和设计历史的F3Z。
