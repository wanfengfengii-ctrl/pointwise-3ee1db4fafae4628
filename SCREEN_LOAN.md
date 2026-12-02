# 共用字幕屏借用

## 展次和安装

中央沿用 README.md 的展次、草稿、冻结和安装接口。`POST /shows` 可额外提交 `shared_screen_id`，指明登记的两屏中哪块共用。共屏时两场均须显式登记同一块 S，使用相同屏规格，专用屏各不相同。先开场者是来源场 A，随后开场者是接用场 B。共享边界限这两场和这一块屏。未显式登记的展次仍执行原活跃屏排他规则。两场为 S 分别沿 `/install` 装妥自己的冻结校样，安装 B 的材料时 A 可继续显示。领播员在两场均开放时办理本次借用。演练期间 S 使用这两份安装，撤借、回借和涉及 S 的联合试读不在本次办理范围内。两场原有的专用屏仍从中央的普通入口办理。

## 办理、现场和查询

- 中央 `POST /screen-loans` 提交 `loan_id`、`from_show_id`、`to_show_id`、`screen_id`，成功返回 200 及 `loan_id`。登记只确认这一次借用的四项绑定。用相同绑定可重投，同号改参或为同一屏对另开借用返回 409。
- 中央 `POST /screen-loans/transfer` 提交 `loan_id`，值班员由此开始交接或继续待核的交接。两场装妥前不能交接。已办成的同号请求可在重开后复领交接原执。屏控现场的 S 只有一份实际画面。A 失去 S 时，它在 S 的现画撤下。交接期间 S 可暂黑。
- 中央 `GET /screen-loans?loan_id=…` 查询。已登记且尚未办理时返回 200，`state` 为 `registered`，`current_show_id` 为 A。办理后尚未核实结果时，办理和查询均返回 202，含 `loan_id` 和 `state: pending`，不得报告 B 已接用。已核定结果时，办理和查询返回 200，含 `loan_id`、`state: transferred`、`current_show_id` 及 `receipt`。原执至少含 `loan_id`、`screen_id`、`from_show_id`、`to_show_id`。查询不交接、不出画。
- 屏控 `GET /screen-grant` 用 `show_id` 和 `screen_id` 领取当前有效资格。成功返回 200，`grant` 为领播员可原样交回的非空字符串。已知但尚未获权或已经失权的展次返回 409。该入口本身不转权，也不出画。
- 屏控 `POST /switch` 提交 `show_id`、`screen_id`、`grant`、`picture_id`、`operation_id`。凭已在当地生效的资格和自己的已装画面办首显，中央无回执或停机时也能办理。成功沿用原切屏回执字段。共屏的现场现画及原执分别从屏控的 `GET /current` 和 `GET /receipts` 查取，字段沿用 README.md。转出后查询 A 在 S 的 `picture` 为 null。中央和屏控上的旧式无资格切屏请求都不能为受控 S 新办首显，返回 409。原普通切屏和历史原执仍可沿原入口复领。
- 共屏切屏的操作号在同一屏控账内由 A、B 共用。同号同参复领原执，同号改参返回 409。已知但错场、错屏或不属于该场已装校样的画面返回 409。尚无成功原执且资格无效的请求返回 409，现画与原执账均保持原状。未知引用返回 404，字段无效返回 400。

## 本地联调

`python3 -B borrow_lab.py serve --db central.sqlite3 --port 8765` 启动指定库的服务。联调夹具为中央设置 `FESTIVAL_ROLE=control`，为屏控设置 `FESTIVAL_ROLE=screen`，分别启动进程并传入各自的库。中央使用 `FESTIVAL_SCREEN_URL` 所指的 HTTP 地址访问屏控。夹具可在这条链路上断开请求，或在屏控已经处理后扣回包。屏控现场请求可直接发到屏控地址。默认角色是中央，服务只绑定 `127.0.0.1`。`/health` 用于就绪探测。

`python3 -B borrow_lab.py baseline` 走原登记、装屏、实显、试读与原件查领，展示关 A 释放 S 时 L 的变化，并检查双库夹具和扣回包。`python3 -B borrow_cases.py` 用于实现借用后的联合验收。它复用 `examples/evening.json`，用 A 的 S/L 和 B 的 S/R 核对接用前拒办、屏控已成立而中央失答时的离线首显、重开复领和最终核回。两个演练均通过真实请求取结果，断言失败退出非零。

`.pointwise-runtime.json` 使用版本 1 和 `api` 类型。`setup` 保存准备命令的 argv 列表，`start`、`verify`、`demo` 各保存一条 argv。启动使用 `${POINTWISE_HOST}` 和 `${POINTWISE_PORT}`，`readiness_path` 对应 `/health`。交付时让 `verify` 核对借用链路并保留原回归，让 `demo` 输出实际办理和画面的结果。
