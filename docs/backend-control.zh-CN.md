# 本地受控后端

本地任务把合同确认、执行许可、验收裁决、交付许可和实际交付分别保存。M 的算法和十页架构保持不变。对账、卷宗与语言解释均无授权能力。

正式路径使用 `controlled-init`。原有 `init`、无确认参数的 `Product.create` 继续服务兼容测试和示例，不是正式受控路径。受控任务之后调用同一个 `verify`、`run` 或底层交付入口，都必须消费该任务的许可；不能通过普通状态保存降回测试模式。

以下命令中的路径对应自己准备好的机器合同、候选目录。操作者密钥放在任务、候选、检查工具目录之外。

```powershell
python -m yanji operator-keygen --output D:/operator.key
python -m yanji --store D:/task-store confirm-task --task books --source D:/contract.json --workspace D:/candidate --key D:/operator.key --output D:/confirmed.json
python -m yanji --store D:/task-store controlled-init --task books --contract D:/contract.json --workspace D:/candidate --confirmation D:/confirmed.json --operator-key D:/operator.key
python -m yanji --store D:/task-store authorize-action --task books --operation verify --key D:/operator.key --output D:/check-permission.json
python -m yanji --store D:/task-store verify --task books --permission D:/check-permission.json --operator-key D:/operator.key
python -m yanji --store D:/task-store authorize-action --task books --operation deliver --destination D:/export --key D:/operator.key --output D:/delivery-permission.json
python -m yanji --store D:/task-store deliver --task books --output D:/export --permission D:/delivery-permission.json --operator-key D:/operator.key
python -m yanji --store D:/task-store reconcile --task books --delivery D:/export --output D:/readback-report
```

确认源也可是一份支持领域的语言草案。`yanji_language draft/answer --record-handoffs` 保存实际输入与预览；`confirm-task` 绑定草案原字节和合同摘要。旧语言 `confirm` 只输出草案确认材料，不自动签发正式任务权限。不同草案即使编出同一合同也不能借用旧确认。

`authorize-action` 的操作为 `verify`、`agent_work` 或 `deliver`。`run` 分别接收 `--work-permission` 和 `--check-permission`。默认许可绑定当前候选，只能使用一次，900 秒到期。可显式指定 `--max-uses`、`--ttl-seconds`、`--version-scope task_workspace` 来限定执行预授权；交付始终绑定精确候选、轮次与目的地。操作开始消耗一次，即使随后失败也不返还。撤销用 `revoke-action --permission ... --key ...`。修改合同或检查器仍走原有逐项授权修订机制。

可选记录使用 `yanji-handoff/2`，业务派工和检查仍用 `yanji-message/1`。旧公共协议和精确数值 `yanji-message/2` 的字段与事件含义保持不变。新记录只含宿主计划、发送、接收、可供查看；读取与采用另存 use 原件，不授予权限。合同形成前只有 intent 允许合同摘要未知。

每次动作前从合同、配置及所选操作形成 `expected/<运行编号>.json`，并在任务事件历史固定清单摘要；端点保存在 `communication/<运行编号>`。动态派工、检查和交付分别追加计划。双端和局部清单都消失时仍查独立清单；独立清单也丢失时报告 UNKNOWN。`control` 保存确认、已消费的签名许可、撤销及接收到的操作者记录副本。副本保留来源及摘要，不是宿主重新声称的发送原件。

公共外部程序使用 `{handoff_plan}` 参数接收本轮计划路径；执行端通过 `yanji.peer.read_request` 记录实际读取，并以 `write_reply` 保存自己的真实输出。未部署这些实际端点时，宿主只保留自己收到的事实，缺失端仍未知。发送钩子在进程成功启动、输入已交给进程之后记录；准备输入文件不算发送，启动也不证明已读取。

普通 `status`、`reconcile`、卷宗及 MCP 查询只读。带 `reconcile --output` 的显式发布在原件目录外保存基础报告和可供查看记录，无需语言编译器；`yanji_language report --output` 则另外保存中英文解释及实际读取链。文件、索引、报告可打开不代表人读过、同意或授权。授权历史查询不读取操作者密钥，不重新作出放行决定。

原件读取位于中立的 `record_io`。对账模块缺失不阻断已有权限与合格证据下的验收/交付。可选日志失败独立留下缺口；缺必需业务证据仍由原合同与 M 处理。基础原判和原件可以绕过卷宗和语言编译器查阅。

外部 C08–C14 及 C04 的厂商接收端保持 `NOT_INTEGRATED`。格式、坐标、来源、缺失的测试标为 `SIMULATED_BOUNDARY`，不写成生产接入。相同本地账户的密钥和文件只构成本地控制约定；哈希不是作者身份，全部本地记录被同时改写时没有外部可信锚。专业检查器的业务解释不由这次链路验收证明。

精确版本的 `agent_work` 从 `agent-inputs/<运行编号>` 保留的输入建立独立工作副本 `agent-workspaces/<运行编号>`，真实进程使用该副本。复制后摘要不符合许可则不启动。Agent 完成后，原工作区仍是起始版本才回写；若另一方已修改原目录，保留两边内容并报告冲突。回写会保留原目录为同级 `.yanji-before-<编号>`，记录在 `agent-runs/<运行编号>/workspace-publication.json`；发布失败则恢复原目录，并保留未发布的副本。这是本地版本绑定，不代表厂商沙箱隔离。显式 `task_workspace` 预授权继续使用所授权的可变工作区。

检查阶段的应查清单还会从原合同与选定配置独立核对，清单漏项、额外项和适用范围矛盾单独报告；原始依据不可读取则范围未知。C17 采用记录逐项对照本轮观察、实际采用的裁决原件及其坐标，不凭引用摘要正确就宣布内容一致。

正式对账报告及双语基础报告成功写入后，才记录 C23 可供查阅并引用实际文件。发布中断保留已有文件及 `publication-error.json`，不预记成功；语言解释发布也先保留基础对账报告。可选信道的引用读取失败只记缺口，不阻断有效授权和必要证据下的 M 与交付。

验收合同、固定计划、复验脚本及台账位于 `acceptance/backend-closeout-v1/`。后续五项修复及对应回归见 [修复范围](../acceptance/five-findings/README.zh-CN.md)。原验收记录保持不变，不用有限测试替代完整合同验收。发布、接受及最终冻结由用户决定。
