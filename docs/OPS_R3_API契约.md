# Performance LAB V1.1.0 · R3 API 契约

所有路径以 `/api/ops/` 为前缀。服务区分公网网关、本机普通、本机管理员监听器。网关认证 lab 或 guest 后覆盖上游账号和内部凭据。管理员权限只从专用本机监听器取得。GET 支持 HEAD，响应采用 no-store。普通端的写入须使用同入口 session 的 `X-Ops-Csrf`。非上传 POST 使用 application/json；跨站写入拒绝。

## 分析入口

| 方法及路径 | 请求 | 返回与约束 |
|---|---|---|
| GET session | 无 | role、csrf。guest 的 csrf 为 null |
| GET snapshot / catalog | 无 | 可见活动快照及 revision。catalog 另返回授权模型、原名、源、可见日期及完整指标键。无授权时身份为 null，目录为空 |
| POST query | snapshot 可省略；query 必填；requestId 可选 32 位小写十六进制 | snapshot、queryId、stale、result。每个指标返回 spec、a/b 的 points、summary 和 comparison。calculationPolicy 提示暂缓与缺口规则。点含 date、eligible、status、value；上期为零时保留差额和零基标志 |
| POST query | 单独传 cancel，值为 requestId | 返回 cancelled 布尔值。仅发起主体可以取消自己的执行 |
| POST lineage | 相同 snapshot、query，加 point 含 key、date、period（a 或 b） | 返回本点可见血缘行，按当前字段白名单投影；原名另受 raw 权限控制 |
| POST export | 与已执行查询相同的 snapshot 和 query | 仅向有导出授权的普通用户返回可导出值，列和数值使用同一授权投影。R4 将其渲染为 CSV/PNG |
| GET analysis-templates | 可选 includeDeleted=1 | 返回可见预置、公共及本人模板。可选获取本人墓碑修订号；guest 仅读可见预置和公共模板 |
| POST analysis-templates | name、revision、value | 仅 lab、本机普通可写 lab 作用域。新建 revision=0，更新、删除带观察到的当前修订；value=null 删除。成功返回新 revision |

query 的字段为 source（daily/master）、model、可选 raw、keys、start、end、calendar（natural/cn_workday）、customB 和可选 bStart、bEnd。日期采用 YYYY-MM-DD；customB 为真时 B 两端必填，否则计算前一段等长周期。每期最多 400 天。每个指标需要同一授权条目覆盖该源、模型和两期的日期外界。keys 为目录返回的有序字符串数组，最多 32 项。分析模板 value 的 keys 必填，可附 layout，其 cols 为 1/2，zoom 为 0/7/14，hideAxisGaps 为布尔值。

R4 在用户执行时保存完整请求和响应快照。重新打开血缘及导出时带回该快照；用户修改草稿后须再次执行以生成新结果。更新活动版本时提示 stale，授权失效时清理视图中的旧结果。queryId 是查询摘要，不能代替授权。单一服务进程支持两项正在处理的读取请求、一个计算进程；忙时返回 503，已取消返回 409。

## 管理入口

以下路径均以 `admin/` 开头。本机管理员可先 GET session 取得写入令牌。即使普通主体持有有效分析权限，也无法调用这些操作。

| 方法及相对路径 | 输入 | 成功结果 |
|---|---|---|
| GET status | 无 | snapshot、revision、acl_rev |
| POST upload | application/octet-stream，原始 XLSX，Content-Length 必需 | hash、bytes；单对象最多 64 MiB，校验容器条目、解压预算和哈希 |
| POST candidates | files 各项含 hash、name；可选 config；活动 revision | 返回 id、baseRevision、manifest（清单 SHA）。files 采用 daily/master/mapping/dictionary；config 支持 aliases、reviews、calendar、maRows、maSource、manual |
| POST validate | id | 受控进程读取原件，返回 VALIDATED、各源事实数和资源回执；失败候选保留 DRAFT |
| POST inspect | id，可带 compareTo | 返回清单、状态、previewReady、字典目录、暂缓记录、逐项 before/after 差异及各源指标。默认与父版本对照；尚未验证时不输出差异 |
| POST deferred | id、dictionaryRow、可选 offset | 最多 100 条原证据，含源、表、坐标、原值及状态，next 可继续；独立于计算事实 |
| POST publish / reactivate | id、revision、manifest | 首次发布或回切已退休版本，校验输入、当前引擎和基准。成功返回新活动 id、revision、manifest |
| GET access / POST access | GET 读当前授权；POST 含 role、grants、当前 ACL revision | 按主体整组替换，成功增加 revision。grants 为空撤销该主体全部授权 |
| GET/POST public-templates、report-templates | 写入同模板 CAS；可读墓碑 | 公共分析模板与管理员报告模板独立。报告模板沿用原核模板格式，报告计算时验证布局及输入 |
| POST reports/calculate | snapshot、source、templateRef（name、revision） | 服务端按原件与已保存模板复算；返回 id、snapshot、fingerprint、result、budget。result 含 calculation、audit 及 dependencies；后者列出该事实源因暂缓排除的字典行和观测数 |
| POST reports/read、reports/confirm | 读取用 id；确认另加 fingerprint、confirmed=true | 返回确认状态、快照、模板修订、版式和原结果。确认前需审核无阻断、模板与活动版本仍匹配 |
| POST history | type 为 snapshots 或 reports，可选 offset | 按新到旧分页返回 100 个条目，next 可继续 |

授权条目包括 source、model、keys、from、to、raw（原名）、fields（血缘白名单）、export 和可选 snapshot、expiresAt（含时区）。省略 snapshot 时绑定当前活动快照。允许的血缘字段列于 `operations/access.py` 的 LINEAGE。匿名、guest 写模板/导出、直连上游缺凭据、错误域或过期权限均被拒绝。普通请求没有获取原件、报告或备份的路由。

## R4 处理约定

400 表示输入不符合契约，403 表示当前无权操作，404 表示入口或引用不可见，405 表示方法错误。409 需区分修订冲突、查询取消、活动版本变化和历史引擎不可用；413 提示缩小请求或期间，422 展示管理预检/审核问题，503 提示稍后重试。所有管理确认都须使用服务器返回的修订或指纹。R4 需分别接入普通分析文档和管理文档的报告、配置两视图。R6 验收服务端投影与实际下载的字段一致，R7 再验证正式 TLS 及入口。
