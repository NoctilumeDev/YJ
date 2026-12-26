"""Stable review questions. An absent record cannot remove a component from the list."""
from ..exchange import HANDOFF_ROUTES, ROUTES

# Component ID, name, question, comparison to make and limit of the evidence.
# The two languages share a single inventory and the same references.
_QUESTIONS = (
    ("intent", "需求", "Request",
     "当初要解决什么问题？", "What did the requester ask for?",
     "对照原话、补充回答和排除范围。草案里的转述可能已漏掉条件。",
     "Compare the original words, follow-up answers and exclusions. A draft can omit a condition."),
    ("down", "向下语言编译", "Draft compiler",
     "草案有没有改动要求？", "Did the draft change the requirement?",
     "把用户选择和实际比较规则放在一起。确认草案只对被确认的那份内容有效。",
     "Compare each choice with its actual rule. A confirmation applies only to that draft."),
    ("contract", "合同", "Contract",
     "这一轮究竟约定查哪些事？", "Which requirements applied to this run?",
     "核对合同版本、前提、检查清单和修订记录。总数相同也可能换了检查项。",
     "Check the revision, prerequisites, checklist and change records. Equal totals can hide substituted checks."),
    ("host", "任务调度", "Host",
     "交给执行方的任务和版本对吗？", "Did the host dispatch the intended task and version?",
     "比较本轮请求、候选版本和选定工具。登记了工具不能证明它已经执行。",
     "Compare the run request, candidate version and selected tools. A selection cannot prove execution."),
    ("ai", "AI", "AI",
     "模型实际收到了什么？", "What did the model actually receive?",
     "查模型提供方保存的输入和回复。只有 Agent 的转述时，无法核实模型的输入和内部操作。",
     "Look for inputs and replies retained by the model provider. Agent reports alone cannot establish model inputs or actions."),
    ("agent", "Agent", "Agent",
     "回复与实际操作一致吗？", "Does the reply match the work?",
     "对照派工、回复和进程记录。声称完成不代表已验收。",
     "Compare the assignment, reply and process records. A completion claim cannot establish acceptance."),
    ("harness", "Harness", "Harness",
     "工具调用和授权能逐次对上吗？", "Does each tool call match a permission?",
     "按调用编号比较请求、调度和返回。厂商日志缺失时，无法确认每次调用都获准。",
     "Compare request, dispatch and return by call ID. Without provider logs, per-call permission remains unverified."),
    ("sandbox", "沙箱", "Sandbox",
     "实际运行环境留下了什么？", "What did the runtime record?",
     "查进程、执行环境与独立观察。仅凭本机进程日志无法确认云端权限隔离。",
     "Check process, environment and separate observations. Local logs cannot establish cloud isolation."),
    ("provider", "业务原件", "Originals",
     "实际结果能从原件复核吗？", "Can the result be checked against original records?",
     "查数据库、业务回执或原始输出。检查器能改写的附件不能证明独立保管。",
     "Inspect a database, business receipt or raw output. An attachment writable by the checker cannot establish independent custody."),
    ("checker", "检查器", "Checker",
     "检查器按要求取到了什么值？", "What did the checker measure?",
     "对照本次调用、原件和上报值。查谁写了检查器、是否和程序同源、是否用过已知正反例。单个 true 无法回答这些问题。",
     "Compare this call, originals and reported values. Check authorship, shared sources and known good and bad controls. A lone true cannot establish these."),
    ("adapter", "证据适配", "Evidence adapter",
     "从上报到采用，值或类型变了吗？", "Did a value or its type change before evaluation?",
     "逐项核对回复、有效标记和证据。captured_at 在新版记录宿主收到结果的时间，旧版取请求时间。业务采样时间查原件。",
     "Compare the reply, validity and evidence. captured_at records host receipt in v2 and request time in v1. See originals for sampling time."),
    ("m", "验迹 M", "Yanji M",
     "哪条规则采用了哪份证据？", "Which evidence did the rule use?",
     "核对合同、封存规则、两侧操作数和逐项原判。通过只覆盖已约定且有证据支持的内容。",
     "Check the contract, sealed rules, both operands and original decisions. A pass covers only agreed and evidenced requirements."),
    ("channels", "信道", "Channels",
     "发出、收到和实际使用能分清吗？", "Can you distinguish sending, receiving and use?",
     "从应有清单逐项查两端记录。收发相同也可能源头报错。可查阅不证明已读或已使用。",
     "Start with the required list and check both ends. Matching records can share a source error. Availability cannot establish reading or use."),
    ("reconciliation", "全局对账", "Reconciliation",
     "各方记录有冲突或共同遗漏吗？", "Do records conflict or share an omission?",
     "对照合同、交接双方和执行记录。未发现差异时仍需留意共同来源。对账不决定交付。",
     "Compare the contract, both endpoints and execution. Agreement can conceal a shared source. Reconciliation never authorizes delivery."),
    ("up", "向上语言编译", "Report compiler",
     "说明有没有改变原判的意思？", "Did the explanation change the meaning?",
     "核对原始字段、裁决和报告。字段名不能自行决定业务含义，观察声明也可能与原件不同。",
     "Compare original fields, verdicts and wording. Field names alone do not establish business meaning. A report may differ from original observations."),
    ("authorization", "人工决定", "Decisions",
     "谁批准了什么，范围到哪一步？", "Who authorized what and for which scope?",
     "分开核对草案确认、执行许可和交付决定。缺少决定时，不能推断拒绝、暂缓或同意。",
     "Separate draft confirmation, permission to execute and delivery decisions. A missing decision cannot show refusal, hold or consent."),
    ("delivery", "交付", "Delivery",
     "实际交付的是获准的那一版吗？", "Was the authorized version delivered?",
     "对照决定、交付请求、收据和目标端读回。验收通过不代表已经授权或交付。",
     "Compare the decision, request, receipt and destination readback. Acceptance cannot prove permission or delivery."),
    ("dossier", "卷宗", "Dossier",
     "能返回正确轮次的原件吗？", "Can you reach the originals from the right run?",
     "按任务、轮次、对象和摘要回查。索引只覆盖选定范围。无法关联的材料单列，仍可直接查看原件。",
     "Check task, run, object and hash. The index covers selected records only. Unmatched records stay separate and originals remain directly accessible."),
)


def catalogue():
    return [dict(id=key, label=dict(zh=zh, en=en), question=dict(zh=q, en=qe), guide=dict(zh=g, en=ge))
            for key, zh, en, q, qe, g, ge in _QUESTIONS]


# Related review points, not replacements for exchange.ROUTES. A role may serve more than one
# purpose. The compiler, in particular, is used in two different directions.
ROUTE_COMPONENTS = {
    "intent": ("intent", "down"), "draft_preview": ("down", "intent"),
    "confirmation": ("authorization", "host"), "requirements": ("contract", "m"),
    "execution_permission": ("authorization", "harness"), "delivery_permission": ("authorization", "delivery"),
    "assignment": ("host", "agent"), "tool_request": ("agent", "harness"),
    "dispatch": ("harness", "sandbox"), "tool_result": ("sandbox", "harness"),
    "tool_reply": ("harness", "agent"), "tool_history": ("harness", "adapter"),
    "execution": ("sandbox", "adapter"), "business_evidence": ("provider", "adapter"),
    "check_request": ("host", "checker"), "checker_findings": ("checker", "adapter"),
    "claim": ("agent", "adapter"), "verdict": ("m", "delivery"),
    "delivery": ("delivery", "dossier"), "readback": ("provider", "reconciliation"),
    "original": ("provider", "dossier"), "verdict_report": ("m", "dossier"),
    "differences": ("reconciliation", "dossier"), "verdict_explanation": ("m", "up"),
    "difference_explanation": ("reconciliation", "up"), "explanation": ("up", "dossier"),
    "agent_report": ("agent", "dossier"),
    "m1_input": ("checker", "m"), "m1_report": ("m", "checker"),
    "m2_input": ("checker", "m"), "m2_report": ("m", "checker"),
}


def route_catalogue(nodes=()):
    routes = HANDOFF_ROUTES if any(r.get("channel") in HANDOFF_ROUTES and r["channel"] not in ROUTES
                                   for n in nodes for r in [*n["handoffs"], *n["records"]]) else ROUTES
    return [dict(channel=name, source=source, recipient=recipient, components=list(ROUTE_COMPONENTS[name]))
            for name, (source, recipient) in routes.items()]
