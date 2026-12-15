# 接手或改进验迹

[首页](README.md) · [English](CONTRIBUTING.md) · [写作约定](AGENTS.zh-CN.md)

先试[一单和两行原件](docs/zh-CN/evidence.md)。对照合同，从原件往后查，找出第一处已经回答不了原问题的记录。保留第一次失败，再加一组应该正常通过的对照。

## 按问题找代码

| 要查什么 | 从哪里看 |
| --- | --- |
| 合同要求了什么？ | [合同校验](src/yanji/contract.py)、[计划与证据](src/yanji/proof.py) |
| 哪份附件能支持这个回复？ | [原件核对](src/yanji/raw_bindings.py)、[命令适配器](src/yanji/command_adapter.py) |
| 裁决采用的还是同一个值吗？ | [执行流程](src/yanji/workflow.py)、[原件关联](src/yanji/inspection/bindings.py)、[对账](src/yanji/reconcile.py) |
| 人和 Agent 看到的是哪一版？ | [自动收录](src/yanji/inspection/inbox.py)、[快照回读](src/yanji/inspection/snapshot.py)、[MCP](src/yanji/mcp.py)、[前端](frontend/) |
| 导出的副本哪里不同？ | [交付回读](src/yanji/delivery_review.py)、[核对步骤](docs/zh-CN/reconcile.md) |

## 复现一次修改

用干净的仓库副本和新虚拟环境。在仓库根目录运行下列命令。可以使用已测过的 Python 3.13 和 Node 24。可选的 MCP 工具使用安装后的产品。只有构建或测试前端才需要 TypeScript。

```console
python scripts/test_all.py
python -m pip install ".[mcp]"
python -I -B -X utf8 scripts/smoke_review.py
npm --prefix frontend ci --ignore-scripts --no-audit --no-fund
npm --prefix frontend test
```

修改 TypeScript 后运行 `npm --prefix frontend run build`，把生成的前端文件一起提交。按需跑[组件对照](casebook/cases/component-review/README.md)，核对 [Windows 和 Linux 的检查步骤](.github/workflows/check.yml)。宽屏、窄屏都用中英文打开一次。复制一条引用，确认能回到同一任务、轮次和字段。

## 把修补交给下一位

- 记下提交、环境、首次失败、运行命令、修改后的结果和跳过项。改动索引时重算派生摘要，确认报错确实指向要查的问题。还要试一次合法变化和一次缺证。
- 保留冻结的 M 文件、历史裁决和原件。对账发现差异，留给人复核。导出需要单独授权。
- 区分本地资料和公开材料。检查副本内的路径、参数、业务数据、凭据和源码。对外提供别人能跑的小例子。
- 发布时用合并后的提交构建 wheel，在仓库外的新环境安装。核对摘要，回读导出的文件，附上对应的源码、检查结果和剩余限制。保留旧版的查阅入口。
