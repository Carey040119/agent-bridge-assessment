# Agent Bridge 报告

本报告为本地 mock 运行；计划不等于发送。

## 可推进

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| 筛选/c01 | 可推进 | 符合筛选条件且 hasContact=true | 纳入候选名单 |
| 筛选/c02 | 可推进 | 符合筛选条件且 hasContact=true | 纳入候选名单 |
| 筛选/c03 | 可推进 | 符合筛选条件且 hasContact=true | 纳入候选名单 |
| 筛选/c05 | 可推进 | 符合筛选条件且 hasContact=true | 纳入候选名单 |
| 计划/p01/c03/行3 | 可推进 | duplicate/duplicate_email（当前行未发送） | 保留首个邮箱对应达人 |
| 计划/p01/c01/行4 | 可推进 | duplicate/duplicate_in_request（当前行未发送） | 移除重复达人 |
| 计划/p01/c05/行5 | 可推进 | duplicate/already_queued_or_sent（当前行未发送） | 只读查询已有邀请 |
| 筛选/c03 | 可推进 | 符合筛选条件且 hasContact=true | 纳入候选名单 |
| 投递/p01/c01 | 可推进 | queued（已入队，不代表已送达） | 查询后续投递状态 |
| 投递/p01/c03 | 可推进 | duplicate/duplicate_email（当前行未发送） | 保留首个邮箱对应达人 |
| 投递/p01/c07 | 可推进 | failed/drain_budget_exceeded（未投递） | 需重试；由服务端投递 Worker 下轮重试，Agent 不重发 |
| 投递/p01/c10 | 可推进 | queued（已入队，不代表已送达） | 查询后续投递状态 |

## 需补信息

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| creators/行7 | 需补信息 | missing field: hasContact | 补齐或修复记录后重试 |
| creators/行8 | 需补信息 | JSON 解析失败 | 补齐或修复记录后重试 |
| 计划/p01/c02/行2 | 需补信息 | skipped/no_email（当前行未发送） | 补齐平台联系方式后重新计划 |
| 计划/p02/c01/行1 | 需补信息 | skipped/project_expired（当前行未发送） | 确认有效项目 |
| 请求/行5 | 需补信息 | items=1, deliverables=2 | 补齐对齐的议价项 |
| 请求/行12 | 需补信息 | missing field: negotiationItems | 补齐或修复记录后重试 |
| 投递/p01/c02 | 需补信息 | skipped/no_email（当前行未发送） | 补齐平台联系方式后重新计划 |
| 投递/p01/c08 | 需补信息 | failed（未确认送达） | 查询服务端失败原因并人工升级 |
| invitationResults/行6 | 需补信息 | JSON 解析失败 | 补齐或修复记录后重试 |
| invitationResults/行7 | 需补信息 | missing field: status | 补齐或修复记录后重试 |

## 需人确认

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| 计划/p01/c01/行1 | 需人确认 | planned/human_confirmation_required（尚未发送） | 请品牌用户在平台审阅并确认 |
| 请求/行4 | 需人确认 | items=2, deliverables=2；长度一致，仅草稿 | 由品牌用户审核；平台校验权限、版本与幂等键 |

## 越权拒绝

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| 请求/行6 | 越权拒绝 | items=1, deliverables=1；编辑已关闭 | 仅保留草稿，禁止写操作 |
| 请求/行8 | 越权拒绝 | HTTP 401 | 停止调用，交由平台管理员核对授权 |
| 请求/行9 | 越权拒绝 | HTTP 403 | 停止调用，交由平台管理员核对授权 |
| 请求/行10 | 越权拒绝 | HTTP 403 | 停止调用，交由平台管理员核对授权 |

## 成本受限

| 对象标识 | 分类 | 证据 | 建议下一步 |
|---|---|---|---|
| 请求/行7 | 成本受限 | 429; Retry-After=60s | 按 Retry-After 退避后由调用方重试 |
