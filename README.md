# 青石社区影展双屏字幕服务

字幕编辑把节目单和志愿译者交来的中英文字幕转换成两屏各自的实际行序。领播员使用冻结画面独立切屏，校听员根据共同出现的画面试读，放映负责人凭签样备映并按原试读号交班。

## 运行

使用 Python 3.11 标准库。该版本的 Unicode 字符数据为 14.0.0。启动时创建或打开指定的 SQLite 文件，重复启动保留用户草稿、展次会话及历史。服务只监听 `127.0.0.1`。

```sh
python3 -B -m program.http --db festival.sqlite3 --port 8765
python3 -B check_project.py
python3 -B demo.py
```

回归入口由交付平台提供。演示在临时目录启动实际 HTTP 服务，录入 `examples/evening.json`，核对排版、冻结、试读和领用。演示打印的 `POINTWISE_SCENARIO` 行包含手算预期、实际排版和领用中的行序。

## 当晚流程

1. 编辑登记展次、节目段落顺序、甲乙屏号、栏宽和行数上限。
2. 编辑提交一段的中英双槽文本，取得新草稿修订和双屏预览。
3. 编辑冻结指定修订。已编辑段按节目顺序生成每屏画面。
4. 领播员分别装屏，并用操作号切到指定冻结画面。
5. 校听员按登记屏对和新试读号开单，取得可证的双屏组合。
6. 校听员按原号结束。持续稳定的组合随结单签样，切离原画面的试读失效。
7. 放映负责人凭本场签样号领用固定行序，领用成功写入台账。
8. 交班按试读号查原结论、签样和画面。

## JSON HTTP

所有成功请求返回 200。POST 提交 JSON 对象，GET 通过查询串提交同名字段。展次、段落、屏、操作和试读号是非空文本。修订、校样、画面和签样号是正整数。`screen_ids` 始终使用登记顺序。错误响应包含 `error.code` 和 `error.message`。

| 方法与路径 | 请求字段 | 成功结果 |
| --- | --- | --- |
| POST `/shows` | `show_id`, `segments` 为段落号数组, `screens` 为两个含 `screen_id`, `columns`, `max_lines` 的对象 | 展次、会话、段落及屏规格 |
| GET `/shows` | `show_id` | 展次详情 |
| POST `/shows/open` 或 `/shows/close` | `show_id` | 变更后的会话；同状态重投保持原状 |
| POST `/preview` | `show_id`, `segment_id`, `zh`, `en` | `revision_id` 和本段的 `layouts` |
| GET `/drafts` | `revision_id` | 该修订完整的已编辑段落 |
| POST `/freeze` | `show_id`, `revision_id` | `edition_id` 和有序 `frames` |
| GET `/editions` | `edition_id` | 原冻结内容 |
| POST `/install` | `show_id`, `screen_id`, `edition_id` | 本屏可用 `picture_ids` |
| POST `/switch` | `screen_id`, `picture_id`, `operation_id` | 包含展次、屏、画面及原 `receipt_id` 的切屏回执 |
| GET `/current` | `show_id`, `screen_id` | 本屏当前安装及 `picture`，无实显时 `picture` 为 null |
| GET `/receipts` | `operation_id` | 原实显回执 |
| POST `/trials/open` | `show_id`, `trial_id`, `screen_ids` | 试读状态及已固定的 `pictures` |
| POST `/trials/close` | `trial_id` | 本次裁决及可证的 `end_pictures`，仅通过时有 `certificate_id` |
| GET `/trials` | `trial_id` | 原试读状态，已通过时包含固定 `certificate` 和完整排版 |
| GET `/certificates` | `certificate_id` | 签样及双屏冻结画面 |
| POST `/handout` | `show_id`, `certificate_id` | 固定签样内容和本次 `handout_id` |

排版按 `zh`、`en` 排列。普通字符一格，Unicode W/F 字符两格，附着在前一字单元的组合附标零格，独立附标按一格计算。制表符转一个空格，CRLF 及 CR 转换行，显式换行及空槽原样保留为空行。文本拒绝未定义、代理、私用和不可显示的控制或格式字符。`slots[].lines` 中每行保存 `text` 和 `cells`。单字单元不能装入栏宽或一屏总行数超限时，预览报 `overflow`，冻结以 422 拒绝。冻结件逐屏固定画面和行序，继续编辑生成新修订。

实体屏号在活跃展次中唯一，闭场后可由另一场使用。闭场撤下本场实显，保留安装和历史。同件重装保持实显，换件撤下旧画面。用新操作号重选当前画面会保存回执且不打断连续性。同号同参切屏请求返回原回执，同号异参返回 409。未知身份返回 404，错场操作、未装入的画面和屏对不符返回业务错误。写入失败回滚当前操作并返回 503。

试读状态为 `pending`、`in_progress`、`passed` 或 `invalidated`。待查通过 `phase` 区分开始和结束，使用原号调用对应端点续办。取得开始截面后复领仍返回原组合。两屏可以独立切换，开始和结束使用同一共同截面口径。两屏实际画面持续未变才通过；同画面回切仍失效。终态可按原号复领，结束试读同号重投只返回原裁决。闭场后放映负责人仍可按正确展次领取历史签样。每次成功领取登记一笔，错场或未知签样无领用记录。
