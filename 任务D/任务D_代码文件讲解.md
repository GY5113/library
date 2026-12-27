# 任务 D 代码文件讲解

这是我自己对着代码整理的走读笔记，按"先跑起来的主线、再辅助脚本、再页面、最后样式"的顺序。每个文件说清楚三件事：它管什么、关键地方怎么写的、为什么要这样。

## 一、主线上跑的文件

### config.py

最简单的一个，把全组的环境参数集中放在这。

`DB_CONFIG` 里是 host、port、user、password、database 五项，都用 `os.getenv` 取环境变量，取不到就用默认值。演示环境图省事，密码直接写了默认值；真要换机器，改这个文件或者设环境变量都行，其他代码不用动。`SECRET_KEY` 是 Flask 给 session 签名用的，读者登录后存在 session 里的身份就靠它防篡改。

`DEFAULT_LIBRARIAN_ID = "L002"` 是借还接口的默认经办馆员。C 的 `sp_borrow` 要一个馆员工号做留痕，D 这边页面调用时没让人手填，就统一记成 L002。

### db.py

这一层只做一件事：管数据库连接和数据库对象探测，不掺业务。

`get_connection()` 每次新建连接，用 `DictCursor` 让查询结果直接是字典（后面模板里写 `row.title` 就靠这个），字符集 utf8mb4，开了 `MULTI_STATEMENTS`，`autocommit=False` 交给调用方决定提交时机。连接建立后会读取当前请求 session 中的登录角色（`app.py` 的 `TabSessionInterface` 会把当前标签页 `sid` 对应的会话绑定到 `session`，所以读到的就是该标签页的身份）并设置会话隔离级别：系统管理员用 `REPEATABLE READ`，馆员和读者用 `READ COMMITTED`。馆员和读者与 C 的存储过程事务隔离级别一致；查询结束立即关闭连接，因此读者 1 借还后，读者 2 刷新页面即可看到最新的副本状态和可借数量。

对外的三个操作函数分得很清楚：

- `query()` 只读，`fetchall()` 后返回，`finally` 里关连接。
- `execute()` 写，执行完 `commit()`，出错就 `rollback()` 再抛出去。
- `call_procedure()` 是调用 C 的存储过程用的，也是这个文件里最绕的一个。它用普通 `Cursor` 而不是 `DictCursor`，因为 OUT 参数要按位置取。`params` 里传 `None` 的位置视为 OUT，调用 `callproc` 后，pymysql 会把 OUT 值放到 `@_过程名_索引` 这种会话变量里，所以再 `SELECT @_过程名_索引` 逐个读回来。这套约定是和 C 的过程参数一一对应的，位置弄错文案就反了。

`object_exists()` 查 `information_schema`，判断某类对象（VIEW / PROCEDURE / FUNCTION / TRIGGER / TABLE）在不在。

`bootstrap_if_needed()` 在启动或首次请求时调用，读同目录的 `d_objects.sql`，用正则按 `-- @object 类型:名称` 切成一段一段，每段先查存在性，缺的才建。这样做是为了重复启动不报错，也不会覆盖 C 建好的对象。设置环境变量 `LIB_DB_BOOTSTRAP=0` 只会跳过首次对象补建，`app.py` 首次请求前仍会执行 `migrate_if_needed()` 补做结构升级。

`migrate_if_needed()` 负责已有库的兼容升级：先用 `SHOW CREATE TABLE reservation` 检查预约状态约束是否已包含“已取消”，没有就 ALTER 补上；再查 `information_schema.STATISTICS`，如果 `renew_request` 还存在旧的永久唯一索引 `uk_renew_request_reader_isbn`，就删掉并改成普通索引 `idx_renew_request_reader_isbn (reader_id, isbn, status)`，让续借失败后可以重新申请。`bootstrap_if_needed()` 最后会调用它；恢复旧备份后 `app.py` 也会重新调用。

### d_objects.sql

D 自己补建的库对象是 `sys_user` 登录表、站内消息用的 `message` 和 `message_recipient` 表，以及续借申请用的 `renew_request` 表。

B 的 9 张业务表里没有账号表，可 D 要登录，所以补 `sys_user`。字段里 `account` 是登录账号（馆员工号或读者学号），`password_hash` 存 64 位 SHA-256 摘要，`role` 用 CHECK 限定读者/馆员/系统管理员三种，`ref_id` 指回读者编号或馆员工号——读者登录时靠它左连到 `reader` 表带出学号。`message` 存发件人、主题、正文和发送时间，`message_recipient` 按消息编号和收件人账号记录已读时间，催还通知和用户互发的站内消息都写在这两张表里。

`renew_request` 存读者续借申请：借阅编号、读者编号、ISBN、申请时间、状态（待审核/处理中/已同意/已拒绝）、审核时间、经办馆员、审核说明和办理后的新应还日期。这里故意没有给 `(reader_id, isbn)` 加唯一约束，而是建了普通索引 `idx_renew_request_reader_isbn (reader_id, isbn, status)`：申请被拒绝或系统续借失败时续借机会保留，读者可以重新申请；只有“待审核 / 处理中 / 已同意”才算有效申请，是否已有有效申请由 `services.apply_renewal()` 用读者行锁串行检查，成功续借后也会被这条规则拦住，不能再次申请。

`INSERT IGNORE` 先塞了四个初始演示账号：admin、lib001、两个读者学号，密码摘要都是 123456 算出来的。其余在册读者和馆员的账号由 `services.sync_registered_accounts()` 在启动和读者增删改时自动补齐：读者账号用学号、馆员账号用工号小写（如 l003），默认密码统一为 123456，角色为“注销”的读者账号会自动置为“停用”。文件开头每个对象的 `-- @object TABLE:sys_user` 标记是给 `db.py` 解析用的，不能删。

### services.py

最大的一个文件，业务全在这里。路由层只管传参数，真正的业务流转、SQL 和并发控制都在这一层。大致分四块。

第一块是登录和基础数据。`sync_registered_accounts()` 负责把 `reader` 和 `librarian` 里的所有在册人员同步到 `sys_user`：没有账号的自动补建，已有账号的同步姓名、学号/工号和状态，读者“注销”时账号置为“停用”。`create_reader()`、`update_reader()` 和 `delete_reader()` 都会调用它或同步删除账号，所以通过页面新增读者后也能直接用学号和默认密码 123456 登录。

`authenticate()` 把明文密码算成 SHA-256 再和库里比对，查的时候左连 `reader`，并且加了一条 `u.role = '读者'` 的关联条件，读者如果关联不到 reader 记录就直接返回 None，防止出现有账号但没身份的脏数据。

读者、图书、副本、分类的增删改查都是常规参数化 SQL。值得说的是几个删除函数都先查依赖：`delete_reader()` 看有没有在借和未缴罚款；`delete_book()` 看有没有副本、未归还借阅、预约和续借申请；`delete_copy()` 看是不是正在借出、是不是预约保留，以及有没有借阅历史；`delete_category()` 看底下有没有书目，保证不能删有下属书籍的分类，也不能让书籍失去分类归纳。有依赖就返回 `(False, 原因)` 让页面给出提示，而不是直接删了触发外键报错。列表查询把关键字用 `_like()` 包成 `%关键字%` 再做 LIKE，`_like()` 会先转义反斜杠、`%` 和 `_`，避免用户输入被当成通配符；副本列表 `list_copies(isbn, q)` 同时支持按条码 / ISBN / 书名关键字和 ISBN 组合过滤。

第二块是调用 C 的对象。`_proc_message()` 把结果码翻成页面文案，代码是 `OK` 就加"成功："前缀，否则"失败："。借书、还书、预约、缴费等业务函数都是一层 `call_procedure`，续借则在调用过程外增加了申请审核流程：

- `borrow()` 给 `sp_borrow` 传读者证号、条码、默认馆员工号三个 IN，取 `outputs[1]` 结果码和 `outputs[2]` 说明（`outputs[0]` 是借阅号，页面没用）。
- `return_book()` 给 `sp_return` 传条码，取回罚款金额 `outputs[1]`、结果码 `outputs[2]`、说明 `outputs[3]`，返回的是消息和罚款两个值。
- `renew()` 保留了对 `sp_renew` 的调用：先按借阅号反查 `reader_no`，再调过程把应还日展期 30 天。现在它不再由读者直接触发，而是由 `approve_renewal()` 在审核同意后自动调用。
- 续借申请这一块新增了 `apply_renewal(reader_id, borrow_id)`、`list_renew_requests(reader_id=None)`、`approve_renewal(request_id, librarian_id)`、`review_renewal(request_id, librarian_id, approve, note)`：读者只能对本人“借出”记录提交申请；提交时锁读者行，检查同一读者同一 ISBN 是否已有“待审核 / 处理中 / 已同意”的有效申请；馆员同意时先用 `UPDATE ... WHERE status='待审核'` 原子改成“处理中”，只有一个线程能抢占成功，再调用 `renew()`；`sp_renew` 成功则把申请改成“已同意”并记录新应还日，失败或拒绝则改成“已拒绝”并记录说明，续借机会保留，读者可以重新申请。多线程同时点同意时，抢不到“处理中”的请求会收到“该申请已处理”的提示，不会重复调用 `sp_renew`。
- `cancel_reservation(resv_id, reader_id)` 让读者取消本人的“待审核”或“已通过”预约：在一个事务里锁定预约，改成“已取消”；如果原状态是“已通过”，再锁定对应书目、统计该 ISBN 有效已通过预约数与“预约保留”副本数，把多出来的保留副本改回“在馆”，随后提交。取消待审核预约不涉及副本。
- `reserve()` 调 `sp_reserve`，取 `outputs[2]` 和 `outputs[3]`。
- `expire_reservations()` 调 `sp_expire_reservations`，没有入参和 OUT 参数，用来清理超过 3 天的到书预约并顺延给下一位；统计页按钮和 `/api/reservations/expire` 都调用这个服务函数。
- `record_overdue_reminder(borrow_id)` 调用 `sp_record_overdue_reminder`，传入借阅编号并读取 OUT 参数。过程通过 `v_overdue_borrow` 将当前时间写入 `borrow_record.last_reminded_at`，返回 `changed == 1` 表示登记成功。
- `notify_overdue_reader(borrow_id, sender)` 在催还登记成功后执行：按借阅号查 `v_overdue_borrow` 拿到书名、条码、应还日期、逾期天数和估算罚款，再找到对应读者的正常 `sys_user` 账号，调用 `send_message()` 把催还通知发到该读者收件箱，发件人记录为当前登录的馆员或管理员。

这里再强调一次，借书要查的那些规则（账户状态、逾期、罚款上限、可借册数、预约队列）以及续借的资格判断（逾期、次数满、有预约）一条都没写在这个文件里，全在 C 的过程里。D 只负责把参数摆对位置、把 OUT 结果翻译好，另外承担续借申请审核流转、预约取消释放保留副本和多线程并发互斥这些应用侧流程。催还登记也一样：D 校验角色和表单 token，将借阅编号交给 C 的 `sp_record_overdue_reminder`，登记成功后再用 `notify_overdue_reader()` 投递站内催还通知。

第三块是查询统计。`overdue_list()` 和 `borrow_rank()` 直接查 C 的视图，其中 `v_overdue_borrow` 的罚款列叫 `accrued_fine`，这里 `AS` 成模板用的 `fine_amount`。`borrow_stat()` 在 `v_borrow_stat` 基础上补了一个子查询算 `reader_count`（借阅人数），视图本身只给累计借阅量、在借数和可借副本。`category_borrow_summary()` 调 C 的 `sp_category_borrow_summary`，这个过程没有 OUT 参数、直接返回结果集，所以用 `db.query("CALL ...")` 拿，统计页的分类汇总表就用它。

`owed_by_reader()` 是这个文件里最复杂的一条 SQL，按人合并两类欠费：子查询 g 从 `fine` 联 `borrow_record` 汇总未缴罚款，子查询 o 从 `v_overdue_borrow` 联 `reader` 汇总当前逾期累计，主查询再左连这两个子查询相加得到 `total_due`。`include_zero=False` 时用 `HAVING total_due > 0` 把欠费为零的过滤掉。首页的数量卡片和罚款页都用它。`pay_fine()` 调 C 的 `sp_pay_fine`，馆员工号校验、重复缴费判断和缴清后的资格恢复都交给过程，D 不再自己 `UPDATE fine`；重复缴时过程返回"该罚款已缴纳"，页面照着显示。

第四块是站内消息。`list_reader_contacts()`、`list_staff_contacts()` 和 `list_all_contacts()` 提供可选的收件人列表；`send_message()` 校验主题、正文长度和收件人权限后，在一个事务里写入 `message` 和 `message_recipient`；`list_inbox()`、`list_outbox()`、`unread_message_count()` 和 `get_message_detail()` 负责收发件箱、未读数和查看详情，收件人第一次打开时登记 `read_at`。催还登记后的通知也复用 `send_message()`，所以读者在站内消息里就能看到未读提醒。

### app.py

Flask 入口，所有路由、鉴权、标签页会话隔离和多线程运行配置都在这。

开头实现了 `TabSessionInterface`：同一个浏览器所有标签页默认共享 Cookie，后登录的标签页会覆盖先登录的身份。所以服务端维护一张带锁的 `_TAB_SESSIONS` 字典，按标签页 `sid` 分别保存登录身份、flash 提示和备份令牌；`prepare_tab_session()` 在浏览器直接打开新标签页且没有 `sid` 时分配新 `sid` 并重定向，`add_tab_sid()`（`@app.url_defaults`）让所有站内链接和表单 action 自动带上当前 `sid`；`open_session()` 按请求里的 `sid` 读取对应服务端会话并绑定到 Flask 的 `session`，没有 `sid` 的脚本、测试客户端和 JSON 调用仍回退到原生 Cookie 会话。会话存储用 `RLock` 加锁，服务端用 `threaded=True` 多线程运行。所有 GET 检索表单还在模板里放了隐藏 `sid` 字段，避免 GET 提交覆盖 action 查询串后丢掉身份。

开头两个集合是权限的核心：`PUBLIC_ENDPOINTS` 是登录、静态资源、退出、新会话入口，不用登录就能访问；`STAFF_ENDPOINTS` 是馆员和系统管理员可用的一长串路由（读者管理、删改、借还、统计、续借审核、几种审核和 API）。

`before_request` 依次挂了三件事：`ensure_database_schema()` 在首次非静态请求调用 `ensure_database_ready()`，无论 `python app.py` 还是 `flask run` 启动，都会执行 `bootstrap_if_needed()` 补建扩展表并执行 `migrate_if_needed()` 结构升级；`prepare_tab_session()` 负责标签页 `sid`；`require_login()` 在每次请求前做鉴权：白名单直接放行；没登录跳登录页；登录了但角色是读者、又要访问 `STAFF_ENDPOINTS`，就拦下来。拦截分两种返回——`/api/` 开头的返回 403 JSON，普通页面请求 flash 一句再重定向。`/backups` 页面另外在路由内部限制了只有系统管理员可访问，馆员和读者都会得到 403。读者访问 `/readers`、`/fines` 等页面会被重定向回总览而不是跳登录页；读者在图书、副本页面看到的也只有检索查看，没有管理按钮。

`context_processor` 把当前用户注入模板，所以每个模板里都能直接用 `current_user`；`url_defaults` 让模板里的 `url_for` 自动带 `sid`。`_jsonable()` 递归处理要返回 JSON 的数据，`Decimal` 转 `float`，日期时间转 ISO 字符串，不然 `jsonify` 会报错。`_flash_result()` 用消息是否以"成功"开头决定 flash 是绿色还是红色。站内消息相关路由包括 `/messages` 收件箱和发件箱、`POST /messages/send` 发送消息、`GET /messages/<int:message_id>` 查看详情，查看详情时由 `services.get_message_detail()` 登记收件人的已读时间。

路由按功能分段：登录退出、备份与恢复、读者、图书、副本、分类、借还、续借申请与馆员审核、预约与取消、统计查询、罚款、消息，最后是一整片 `/api/` 接口（共 42 条页面路由 + 17 条 API 路由 = 59 条）。页面路由和 API 路由调的是同一批 `services` 函数，区别只是返回模板还是返回 JSON。检索参数方面，读者、图书、副本、借阅记录、罚款的 GET 表单都带隐藏 `sid`；副本页新增关键字 + ISBN 检索，`/api/copies` 也支持 `q` 和 `isbn`，所有角色检索页面与接口都已验证。续借相关路由：`GET /renewals` 续借审核页（读者只看自己的申请，馆员/管理员看全部），`POST /renewals/apply` 读者提交申请，`POST /renewals/<id>/approve` 和 `/reject` 由馆员审核；原来的 `/renew` 与 `/api/renew` 直接续借入口已禁止，只提示“需读者申请、馆员审核同意后系统自动办理”。预约相关路由：`POST /reservations/<id>/cancel` 读者取消自己的预约，只允许读者本人操作；`/reserve` 仍调用 `sp_reserve`，读者学号从 session 取。预约超时清理提供页面入口 `do_expire_reservations()`（统计页按钮）和 JSON 接口 `api_expire_reservations()`（`POST /api/reservations/expire`）。

统计页的催还登记由 `record_overdue_reminder()` 路由处理。`GET /stats` 将会话中的 `overdue_edit_token` 传给模板，清单表单将借阅编号和 token 提交到 `POST /stats/overdue/<int:borrow_id>/reminder`。该接口仅馆员和系统管理员可用，token 校验通过后先调用 `services.record_overdue_reminder()` 登记催还时间；登记成功时再调用 `services.notify_overdue_reader(borrow_id, session["user"])` 给对应读者发站内催还通知。两部分都成功时提示“已登记最近催还时间，并已向读者发送站内催还通知”；登记成功但通知发送失败时提示“已登记最近催还时间，但发送催还通知失败”。

备份与恢复路由 `backups()` 只允许系统管理员进入，GET 展示备份列表和一次性 `backup_token`，POST 先校验 token，再按 `action` 分三种：`backup` 调 `backup.create_backup()`；`roundtrip_category` 调 `backup.export_and_restore_category()`，成功后 flash 出导出路径、实验库、恢复条数和核对通过；`restore` 调 `backup.restore_backup()`。恢复前要求表单带 `confirm_restore=yes`，并用 `_maintenance` 条件变量等待当前请求结束，恢复期间其他请求进入时返回 503；恢复成功后当前管理员退出登录，同时把 `_schema_checked` 置回 False 并调用 `ensure_database_ready()`，重跑对象补建与结构迁移，保证旧备份恢复后也具备扩展表、预约“已取消”状态和续借普通索引。

`__main__` 里按 `LIB_DB_BOOTSTRAP` 决定是否调用 `bootstrap_if_needed()` 补建对象，并调用 `services.sync_registered_accounts()` 同步全部读者、馆员账号；即使跳过对象检查也会调用 `db.migrate_if_needed()`，之后 `app.run(..., debug=True, threaded=True)` 以多线程监听 5000 端口。`_schema_checked` 置 True 避免同一进程每次请求重复检查。

### backup.py

系统管理员网页备份与恢复的后端实现，既做整库备份/恢复，也做分类表 SQL 导出恢复实验；整库恢复配合 C 的 `运维/恢复核对.sql`，分类表实验直接读取 C 的 `运维/备份恢复.sql`。

`create_backup()` 用 `mysqldump --single-transaction --routines --events --triggers` 导出当前业务库，包含表结构、数据、视图、过程、函数、触发器和事件。默认保存到 `%LOCALAPPDATA%\CampusLibrary\Backups`，可用环境变量 `LIB_DB_BACKUP_DIR` 更换目录。备份文件带时间戳和随机后缀，先写 `.partial` 临时文件，写完再改名，避免把半截文件当成有效备份。

`export_and_restore_category()` 是分类表导出与恢复实验：它读取 `任务C/运维/备份恢复.sql`，用正则抽出 `-- @category-export`、`-- @category-load`、`-- @category-verify` 三段 SQL，把 `campus_library.category` 替换成当前 `DB_CONFIG["database"]` 的库名，并把 OUTFILE/LOAD 的文件路径改成 `%s` 占位。连接用 `autocommit=False`，先查 `@@GLOBAL.secure_file_priv` 和 `@@GLOBAL.datadir` 选允许的导出目录并生成随机 TSV 文件名；在 `library_c_restore_lab`（常量 `CATEGORY_LAB`）建库、`CREATE TABLE IF NOT EXISTS category LIKE 业务库.category`，然后依次执行导出、`DELETE FROM category`、`LOAD DATA INFILE`。导入后检查 `warning_count`，再执行核对 SQL，要求结果正好是 `("identical", None, None, None, "PASS")` 才 `commit()`；任何警告、核对失败或异常都会退出且不提交。返回值是 `(path, loaded)`，供路由在页面上回显。

`restore_backup()` 先从备份列表确认文件名合法，再把备份导入临时库验证；验证通过后先自动创建一份“恢复前备份”，然后才覆盖当前业务库。如果覆盖过程中出错，会尝试用恢复前备份把业务库恢复到操作前状态。备份和恢复调用 `mysqldump` / `mysql` 时，账号密码通过临时配置文件传入，不直接写在进程参数里；维护连接支持 `LIB_DB_MAINTENANCE_USER` 和 `LIB_DB_MAINTENANCE_PASSWORD` 环境变量。整库备份包含当前库全部表（含 D 扩展表），恢复后 `app.py` 还会重跑补建对象与结构迁移并重新登录。分类表实验和整库恢复、新备份均已实测。

## 二、辅助脚本

### init_db.py

演示前一键重建库用的，会 `DROP` 掉 `campus_library`，所以只在演示前跑。

它先找 mysql 客户端（PATH 里找不到就去 `C:\Program Files\MySQL` 下常见的安装路径找），然后用 pymysql 连到不指定库的连接上，执行 B 的 `schema.sql` 和 `sample_data.sql`。C 的 `advanced.sql` 里有 `DELIMITER` 定义的触发器过程，pymysql 处理不了，所以用 `subprocess` 调 mysql 客户端把文件喂进去。最后 `bootstrap_if_needed()` 补上 D 的 `sys_user`、消息表和 `renew_request` 并执行 `migrate_if_needed()` 结构升级；之后启动 `app.py` 时 `sync_registered_accounts()` 再把全部读者、馆员账号补齐。这样一条命令就能从零搭出完整演示环境；即使有人用 `flask run` 启动，首次请求前也会补跑对象检查与迁移。

### selftest.py

D 端自测，跑之前建议重建库，因为它真的会借书还书、改数据。

`check()` 收集每条结果并打印 PASS/FAIL。三个辅助函数处理边界：`_reader_id()` 按学号查 reader_id；`_check_over_limit()` 先借满访问学者的 2 册上限再借第三册，最后在 `finally` 里把借阅记录删掉、副本状态改回在馆；`_check_unpaid_fine()` 临时把一笔罚款改成 10 元未缴试借书，也在 `finally` 里恢复原值。

`main()` 里依次检查：基础数据可读、登录与角色权限（用 `app.test_client()` 模拟读者访问 `/readers` 看是否被拦）、正常借书、正常还书、四类借书拒借、逾期视图、续借、预约、统计视图、欠费汇总和罚款登记。能过说明 D 调 C 的过程和视图都接对了。

有两个用例要配合 C 的校验规则来写，改的时候踩过坑：正常借书不能用 `BK000001`，它所属书目有 3 人排队预约，而测试读者不是队首，`sp_borrow` 会以"有更早的有效预约"拒绝；`BK000010` 在样例数据中是预约保留副本，也不能直接借，所以换成无有效预约的在馆副本 `BK000003`；续借不能直接用样例里的 `borrow_id=4`，它的应还日会随时间推移变成逾期，`sp_renew` 会拒绝，所以 `_check_renew()` 临时把应还日挪到未来、续借完再恢复应还日和续借次数。拒借的关键词也对齐了 C 现在的文案（账户状态、可借册数上限、已借出、未缴罚款），早期那套"停借""达到可借上限"已经对不上了。

### requirements.txt

就两个依赖：`Flask>=3.0,<4.0` 和 `PyMySQL>=1.1,<2.0`。`pip install -r requirements.txt` 装完就能跑。

## 三、页面模板

模板都继承 `base.html`，靠 `{% block %}` 填内容。`templates/` 目前共 18 个页面模板，包含借还、续借申请审核、预约取消、站内消息和备份恢复等完整角色视图。

### base.html

母版，定全站骨架。顶部导航按角色显示：读者看不到读者管理、分类、统计、罚款这几项，只有总览、图书、副本、我的借阅、我的续借/预约、消息；馆员能看到续借审核、预约审核、统计和消息；备份与恢复入口只对系统管理员显示，馆员也看不到。站内链接和表单 action 由 `url_for` 自动带当前标签页 `sid`，各检索页面的 GET 表单还放隐藏 `sid` 字段，保证提交检索不会丢掉身份。这一层判断和 `STAFF_ENDPOINTS`、`backups()` 的角色校验是呼应的——后端拦住，前端也不显示入口。中间那段 `get_flashed_messages` 统一渲染操作提示，-green/red 两种样式对应 `flash(..., "ok"/"err")`；`current_user` 和当前 `sid` 由 `app.py` 注入。

### login.html

登录表单，账号密码 POST 到 `/login`。页面提示所有在册读者用学号、馆员用工号登录，默认密码统一为 `123456`，并列出管理员、馆员和读者示例账号；注销读者的账号已停用。另提供“在新标签页以新身份登录”入口，方便同一浏览器开多个标签页分别登不同角色演示，每个标签页有独立 `sid`。

### dashboard.html

总览页，馆员和读者看到的是两套内容，用 `{% if current_user.role != '读者' %}` 分开。

馆员看到六个统计卡片（在册读者、书目、副本、在借、逾期、欠费读者），下面是借书/还书表单和预约表单，再下面是逾期前 5 条和借阅排行前 5 名。读者那一支看不到借还表单，改成显示自己的欠费合计（未缴罚款 + 当前逾期累计）、逾期明细，只能预约；续借不再有直接办理按钮，读者在借阅历史里提交申请等馆员审核。示例数据提示写在页面上，方便演示时照抄。

### readers.html

读者列表，上面一个 GET 筛选表单（关键字 + 账户状态，带隐藏 `sid`），下面表格显示学号、姓名、类型、可借额度、在借数、状态、电话和编辑/删除按钮。状态用不同颜色的 badge 区分。删除按钮带 `confirm()` 二次确认。

### reader_form.html

新增和编辑读者共用这一个模板，靠 `reader` 变量是否为空决定标题和表单初值。编辑时才显示账户状态字段，新增时默认正常。读者类型下拉框把额度和借期一起显示出来，让人一眼看到选的是哪种规则。

### reader_types.html

只读展示 `reader_type` 表：可借册数、借期、最大续借次数。页面底部写明四类读者的具体额度。放这一页是为了说明额度规则放在表里，要改规则改数据就行，不用改代码。

### books.html

书目列表，支持关键字、ISBN、书名、作者、分类组合检索，查询条件用 `request.args` 回显，GET 表单带隐藏 `sid` 防止检索跳登录。表格里的"副本/在馆"两列是 `services.list_books()` 用子查询算出来的。每行有进入副本入口；只有馆员和系统管理员能看到新增书目、编辑、删除等管理操作，读者端只保留检索、查看和副本入口。

### book_form.html

新增/编辑书目共用。ISBN 是主键，编辑时加 `readonly` 不让改（改主键会牵连副本外键）。定价用 `type="number" step="0.01"`，出版年份限了范围。

### copies.html

副本页。馆员和系统管理员上半部分有登记新副本的表单（条码、ISBN 下拉、入馆日期、状态），下半部分是副本列表，每行可以改状态（在馆/借出/预约保留）或删除；读者端看不到登记新副本和更新/删除操作，只保留副本检索与查看。本页新增检索表单：关键字 `q`（条码 / ISBN / 书名）和 ISBN 组合过滤，GET 表单带隐藏 `sid`；从图书页点“副本”进入时会带上该书目 ISBN 过滤。这页体现的是"书目和副本分开"的设计——一种书可以有多个条码，借还针对的是具体副本。

### categories.html

分类的增删改。分类号沿用中图法格式，作为 `book.category_id` 的外键；列表里带一本书目数量，删分类前 `services` 会检查这个数。

### stats.html

查询统计页，四块内容：分类借阅汇总（调 `sp_category_borrow_summary`）、逾期清单、借阅排行、分类与书目统计。页面右上角还有「清理超时预约 · sp_expire_reservations」按钮，用来手动调用 C 的超时预约清理过程。逾期清单每行显示「最近催还时间」。馆员联系读者后点击「催还并发送通知」，表单带 `overdue_edit_token` 提交到 `record_overdue_reminder`：系统登记催还时间，同时把包含书名、条码、应还日期、逾期天数和估算罚款的催还通知发到对应读者的站内消息收件箱；登记后回到本页显示保存的时间和发送结果。页面副标题写明逾期和借阅量查 C 的视图、分类汇总由 C 的过程生成，应用层不重写联查，这也是答辩时想说清楚的一点。

### backups.html

系统管理员专用的备份与恢复页面。最上面是「分类表导出与恢复」卡片，表单带一次性 `backup_token` 和 `action=roundtrip_category`，提交后走 `backup.export_and_restore_category()`；下面是「整库备份」表单（`action=backup`）和「整库恢复」表单（列出备份目录下的 SQL 文件，勾选确认后提交 `action=restore` 和 `confirm_restore=yes`）。页面上同时提示恢复会覆盖当前业务数据，以及分类表导出到 MySQL 服务器 `secure_file_priv` 目录并恢复到实验库的说明。

### history.html

借阅历史。馆员可以按学号和状态查所有人的记录，读者进来只能看自己的——`is_reader` 变量控制学号输入框是否显示，后端 `history()` 里也强制把读者的 `reader_no` 从 session 取，双保险；GET 检索表单带隐藏 `sid`。表格列很全，借出/应还/归还日期、续借次数、罚款、经办馆员都有。读者在仍处于“借出”状态的本人记录行可以点“申请续借”；已经有“待审核 / 处理中 / 已同意”有效申请的记录会显示状态且不能再申请，被拒绝的记录显示“重新申请续借”按钮，允许失败后重申。馆员还能通过 `/renewals` 页面集中审核。底部提示对应的 JSON 接口说明（读者调用始终只返回本人记录）。

### renewals.html

续借审核页 `/renewals`。读者进来只看到自己的续借申请及状态，不会出现同意/拒绝按钮；馆员和系统管理员看到全部申请列表，待审核记录提供“同意”和“拒绝”按钮（带一次性的表单 token），同意后系统自动调用 `sp_renew` 并更新状态和新应还日，拒绝后显示原因并保留读者的续借机会。页面同时展示申请未成功可重申、成功续借后同一本书不能再次申请的规则说明。

### reservations.html

预约列表与审核页。馆员和系统管理员看到全部预约，普通读者只看到自己的预约；读者对本人“待审核”或“已通过”的预约可以点“取消预约”按钮，POST 到 `/reservations/<id>/cancel`，取消后状态变为“已取消”，馆员端显示“预约取消：读者已主动取消该预约”。若取消的是已通过预约，后端会释放预约保留副本。馆员仍可审核待审核预约，读者不能操作他人预约。

### messages.html

站内消息页，包含“写消息”表单、收件箱和发件箱三块。收件人下拉按当前角色显示可选范围：读者只能选馆员或管理员，馆员可选读者或管理员，系统管理员还能选择“全体馆员”“全体读者”“全体馆员和读者”群发；消息主题和正文有长度校验，发送结果用 flash 回显。收件箱列出未读/已读状态并提供查看详情链接，发件箱显示收件人数；提交后 `GET /messages` 和 `POST /messages/send` 都按当前标签页 `sid` 保持身份。

### message_detail.html

单条消息详情页。显示发件人、发送时间、主题和正文，并严格校验权限：只有发件人或收件人能看到，其他人访问会重定向回消息页并提示“消息不存在或无权查看”。收件人首次打开时登记 `read_at` 并标记为已读；发件人打开时显示“收件人及阅读状态”表格，可看到每位收件人是否已读。页面链接由 `url_for` 自动带当前 `sid`。

### fines.html

欠费与罚款页。上半部分按读者汇总欠费（历史未缴 + 当前逾期累计，按人合并），下半部分左右两块：左边是已产生的未缴罚款记录，可以"登记已缴"；右边是当前逾期按天累计的明细，并注明这部分要等还书时才生成 `fine` 记录，所以暂时不能登记缴纳。这个区分和 `owed_by_reader()` 的两类汇总是对上的。

## 四、样式

### static/style.css

纯手写样式，没有框架。开头用 CSS 变量定义了一套配色（navy 主色、orange 强调、ok/err 状态色），全站统一改这里就行。

后面按组件分：顶栏渐变、卡片、栅格（`.grid.stats` 和 `.grid.two` 都用 `auto-fit` + `minmax`，窄屏自动换行）、表格、表单、按钮、badge、flash 提示、登录卡片。状态色用在 badge 和 flash 上，和模板里的 `ok`/`err`/`warn` 类名对应。整体就是让演示页面看着清爽、信息排得开，没什么复杂交互。
