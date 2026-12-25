# Agent Bridge（本地 mock）

本项目实现三个只读/计划/草稿工具，不连接真实 API，不发送邮件，不创建订单，不扣费，不写任何业务数据库。fixture 中的邮箱均为虚构的 example.test 地址，仅模拟服务端解析；不输出明文邮箱。

## 环境、命令、文件

Python 3.10+；仅标准库，无第三方依赖。实测 Python 3.12.16。

从仓库根目录执行：
```bash
cd agent_bridge
python3 agent_bridge.py
python3 -m unittest -v
```

指定路径：
```bash
python3 agent_bridge.py --fixtures fixtures/fixtures.json --out-dir .
```

默认使用脚本同目录的 fixtures/fixtures.json，输出 report.md 和 errors.log。根目录两份文件是相同输出的复制品；如需更新，在 agent_bridge 内运行后执行：
```bash
cp report.md ../report.md
cp errors.log ../errors.log
cmp report.md ../report.md
cmp errors.log ../errors.log
```

输入：creators 使用 creatorId, name, platform, region, language, skinTone, gender, followers, avgViews, hasContact, resolvedEmail（仅 mock 内部）；projects 有 projectId, expired, queuedOrSentCreatorIds；threads 有 threadId, deliverables, editEnabled；requests 含 tool/params 和仅用于模拟故障的 mockError（不属于工具输入）；invitationResults 为服务端观察逐行状态。其中故意放入缺字段、损坏 JSON 字符串与模拟 HTTP 异常，验证隔离。整个 JSON 文件解析失败时无法恢复其记录边界，生成一条错误和报告；列表内坏记录则独立隔离并继续。

输出：report.md 按五大分类分组，列对象标识/分类/证据/建议下一步。errors.log 固定错误码和记录位置，不输出上游原文。报告无时间戳、网络调用或随机数，因此同输入确定性输出。默认 Global/all 为不限制，默认 TikTok/pro；按 creatorId 稳定排序。真实平台须确认邮箱规范化和枚举；这里按 strip+casefold、基础邮箱格式进行局部模拟。

## Mock 与 HTTPS 替换

`execute(data, adapter=None)` 默认将 fixture 上下文绑定到 `call_tool`，形成 `call_tool(tool_name, params)`。可注入同样两个参数的 adapter（已有单测）；生产时把它替换为受信网关的 HTTPS transport，固定域名/超时、连接层限域身份与服务端归属检查，不从 prompt 接收完整 URL、凭据或请求头。生产环境由服务端执行配额预检、真实幂等与权限，不在此 CLI 重构。429 只记录退避建议，不在本地 sleep；drain_budget_exceeded 只报告 Worker 下轮重试，不产生真实发送。真实网关响应应由连接层验证并转成同一内部结构，拒绝原始错误正文与未预期字段。

计划函数仅处理服务端记录，工具输入只接受 projectId/creatorIds；重复 ID 和邮箱按输入次序判定；200 为可计划的不同有效邮箱上限，后续新邮箱标记 batch_limit_exceeded，同邮箱继续去重；1001 行整批拒绝；平台执行前需人工确认并重新校验。对不存在的达人 ID 无法解析联系人，按 no_email 跳过、建议补齐平台数据。编辑关闭不可提交；mock 议价仅验证项数，不产生订单。仅在收到后续平台只读状态中使用 queued，不把计划标成 queued。真实排序、项目时效由平台解释，fixture expired 是确定版本的模拟状态。未实现实际投递、生产网关鉴权、配额扣减或事件版本写入；这些应留在平台服务端。

## 本次真实测试与输出

运行 CLI 的终端输出：
```text
report rows=29; isolated errors=9
```

最终运行 `python3 -m unittest -v` 的结果：14 个测试全部通过（OK）。故意触发的 9 个业务输入错误属于 fixture 覆盖，不是单测失败。报告示例（从真实生成的 report.md 节选）：

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| 计划/p01/c01/行1 | 需人确认 | planned/human_confirmation_required（尚未发送） | 请品牌用户在平台审阅并确认 |
| 投递/p01/c01 | 可推进 | queued（已入队，不代表已送达） | 查询后续投递状态 |
| 投递/p01/c07 | 可推进 | failed/drain_budget_exceeded（未投递） | 需重试；由服务端投递 Worker 下轮重试，Agent 不重发 |
| 请求/行7 | 成本受限 | 429; Retry-After=60s | 按 Retry-After 退避后由调用方重试 |

验证：两次执行的 report.md 与 errors.log 通过 cmp 字节一致检查；根目录与子目录一致；py_compile 成功；检查报告无邮箱明文。修复记录见 answer.md 第四题。以上是实际本地运行及核对结果，不是线上结果；提交者应自行再次执行并核对后再签署邮件声明。
