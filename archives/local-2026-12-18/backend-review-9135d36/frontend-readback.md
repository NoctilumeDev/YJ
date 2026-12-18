# 前端字段提示复核

日期：2026-12-16。后端9135d36已封存后，在独立前端分支继续。

只调整检查器页面对既有JSON的呈现：逐字段保留未指定自动核对的提示；已有要求但没有结果、旧记录缺少要求这两种情况分别显示。没有改变合同、后端、原判或原件。

`frontend-tests.log`：9项通过；8个已提交浏览器脚本与TypeScript源码一致。

复用p0中的none、partial、counted三份卷宗生成frontend-preview，未重新运行检查器。`frontend-preview.log`核对722份原件未变。

实际内嵌浏览器读取http://127.0.0.1:52297/index.html：

- partial第1轮的检查器页：原裁决PASS；/facts/orders的回复和采用值均为1；该字段显示“本字段未指定原件自动核对。”；原始/orders仍显示2项。
- 同页切换英文：“No automatic original comparison for this field.”，回复、采用值与原件不变。
- counted第1轮：原裁决PENDING；/facts/orders仍显示“条数与回复不同”、原件2行、回复1、未进入证据；没有错误显示为未绑定。/facts/finished独立保留未绑定提示。

该浏览器复核确认了实际渲染和语言切换，没有宣称完成新的用户理解度研究。
