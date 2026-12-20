# 后端收尾复验

本目录保留用户合同及开工前冻结清单。`frozen-plan.json` 的 SHA-256：

`09bceb0b8972381a45547fbc9eb9abf254b8ca55f4c7707c51027c9589bf505c`

规则仍为 79 项义务、27 条通道。清单中的 `::I01`、`::C01` 等是验收义务标识；可执行场景由 `tests/test_closeout_*.py` 实现，最终 `obligations.json` 和 `channels.json` 将标识关联到实际测试、调用点、日志和原件。没有删改原合同、旧测试或 M。

在有 Python 3.10+ 的干净候选目录执行（不安装第三方运行时依赖）：

```powershell
python acceptance/backend-closeout-v1/regressions.py --output D:/fresh-regressions --platform windows
python acceptance/backend-closeout-v1/run.py --output D:/fresh-closeout
python acceptance/backend-closeout-v1/review.py --run D:/fresh-closeout --regression D:/fresh-regressions --output D:/fresh-review
python acceptance/backend-closeout-v1/installed.py --run D:/fresh-closeout --output D:/fresh-installed
```

本轮还使用已有 WSL Ubuntu 和 GCC，完整回归通过同一 `regressions.py --platform wsl-full` 运行，输出同一回归目录。Windows 不代替 Linux，Linux 不代替 Windows。`review.py` 要求这两次实际运行记录，环境缺失不能填成功。离线恢复只需解压 `source.zip`；其中保存的 git 基线信息供对照，`run.py` 支持没有 Git 管理目录的解压副本。输出目录必须放在源码目录之外。

安装版复验使用独立虚拟环境，复用已有 pip/setuptools/wheel 构建工具，不联网、不替换全局安装、不增加运行时依赖。它实测独立确认、无许可拒绝、受控检查、交付授权、真实导出、目标读回和只读卷宗。首次环境误用虚拟环境附带的旧 setuptools，缺少 bdist_wheel；已改为 `--without-pip --system-site-packages` 使用本机已有构建工具，失败记录保留。首次验收合同生成缺少 closure，M 入口按原规则拒绝；T01 正常链路现按 closure 分类，预期未变。两项属于复验工具修正，产品代码和已完成完整回归不变。

`run.py` 把完整候选源码压缩保存，并记录每个文件摘要。每个实际场景的临时目录被保留在输出目录 `fixtures`，由 `run.json` 指向；保留命令、系统、Python 版本、日志、状态与实际证据大小。预算为 256 MiB，最多两个测试进程。一次输出目录只创建一次，复验使用新目录，不能覆盖失败记录。

`review.py` 在测试结束后重新读物理原件，核对协议坐标、配对收发、实际采用值、旧/新原判、交付事实、异常和冻结文件；不只读取测试退出码。随后冻结一个命令检查器，由现有受控合同/证据/M 路径再次调用此读取器。自动验收原件在 `host/closeout/attempts/.../acceptance/`。`independent-readback.json` 是检查器观测，不是总裁决；总的机器裁决来自 M。

8 项架构职责、原件独立性、明确人端授权、本地信任说明和翻译语义需用户独立审阅：I01、I03、I04、I09、P01、A02、A06、V04。自动实验为它们提供原件与对照，不代替这项审阅，台账不填写假 PASS。其余 71 项自动义务各自关联 M 结果。外部 BOUNDARY 的规范验收与 `NOT_INTEGRATED` 生产状态分开。

验收结果：`summary.json`、`obligations.json`（79 项）、`channels.json`（27 条）。这些是显式输出，不会修改旧任务，也不会替用户批准、合并或发布。

`*-first.log`、`*-second.log` 和 `*-followup.log` 保留施工阶段的失败和复验轨迹，其中既有新测试接口定位错误，也有实际修复：精确数字记录读写、卷宗对新交接目录的归属识别。最终资格以候选快照上的独立验收原件为准。
