# 校园图书借阅管理系统 C 阶段高级 SQL 功能清单

## 常用文件

- `advanced.sql` 用于安装 C 的业务对象，在 B 的建库脚本和样例数据之后执行。
- `load_data.py` 用于批量导入 CSV，表头示例在 `CSV模板`。
- `backup_daily.ps1` 可在 PowerShell 手动备份一次。D 的管理员页面也提供手动备份与恢复。
- `运维` 收录实际应用授权和单表备份恢复脚本。
- `业务自测.sql` 用于在测试库验证借还书、罚款等功能。

## 执行环境

- MySQL 8.0.16 或更高版本，InnoDB，字符集 utf8mb4。
- 先在数据库客户端依次执行 B 阶段的 `schema.sql`、`sample_data.sql`，再执行本目录的 `advanced.sql`。
- `advanced.sql` 用 `DELIMITER` 定义函数、触发器、过程和事件，可在 MySQL 命令行、Workbench 的 SQL 编辑器中执行。
- 已有库升级催还登记时，执行新版 `advanced.sql` 补齐字段、视图和过程。使用受限网页账号时，再以管理员执行 `运维/应用授权.sql` 恢复过程权限。
- `业务自测.sql` 给出过程、触发器、视图、热门书期和罚款状态的回归步骤，应在测试库执行。
- 过程自行开启事务。客户端应单独调用过程，不能把调用包在另一个事务中。
- 自动预约过期依赖 MySQL 全局变量 `event_scheduler=ON`。可由有权限的管理员运行 `SET GLOBAL event_scheduler = ON;`。事件每小时执行一次，队首顺延时间因此最多有约一小时调度延迟。

## 数据库对象

| 对象 | SQL 名称 | 功能 |
|---|---|---|
| 视图 | `v_overdue_borrow` | 逾期未还明细、逾期天数、当前累计罚款和最近催还时间 |
| 存储过程 | `sp_record_overdue_reminder` | 按借阅编号通过逾期视图更新最近催还时间，返回变更行数 |
| 视图 | `v_borrow_stat` | 每个书目的累计借阅数、在借数和可借副本数，可用于排行与分类统计 |
| 存储过程 | `sp_category_borrow_summary` | 从 `v_borrow_stat` 按分类统计，供 D 的统计页与分类汇总接口调用 |
| 函数 | `fn_calc_fine(due_date, return_time)` | 逾期天数 × 0.10 元，按日计费并保留两位小数 |
| 触发器 | `trg_borrow_before_insert` | 拦截状态不正确、已借出的副本和重复的未还记录 |
| 触发器 | `trg_borrow_after_insert` | 新增借阅后将副本置为“借出”，完成相应预约 |
| 触发器 | `trg_return_after_update` | 归还后自动计罚款，并把副本置为“在馆”或“预约保留” |
| 触发器 | `trg_fine_after_insert` | 累计未缴罚款达到 10 元时，将读者置为“停借” |
| 触发器 | `trg_fine_after_update` | 罚款缴清且没有逾期未还时恢复读者状态 |
| 存储过程 | `sp_borrow` | 校验读者、额度、逾期、罚款、预约队列和副本后事务化借书 |
| 存储过程 | `sp_return` | 还书并返回自动生成的罚款金额 |
| 存储过程 | `sp_renew` | 校验未逾期、续借次数和预约队列，符合条件时顺延 30 天 |
| 存储过程 | `sp_reserve` | 仅在无在馆副本时预约，并在书目行锁内分配队号 |
| 存储过程 | `sp_pay_fine` | 登记罚款缴纳并触发资格恢复检查 |
| 存储过程 | `sp_expire_reservations` | 将超过 3 天的到书预约设为超时并顺延给下一位 |
| 事件 | `evt_reservation_timeout` | 每小时调用超时处理过程 |
| 表 | `data_load_error` | 保存 CSV 导入失败的源文件、行号、错误原因和原始行 JSON |
| 表 | `data_load_batch` | 保存每次 CSV 导入的批次号、成功行数和当前错误明细数 |
| 存储过程 | `sp_update_load_errors` | 由错误明细的触发器调用，维护批次错误数 |
| 触发器 | `trg_load_error_before_insert`、`trg_load_error_insert`、`trg_load_error_delete` | 准备外键对应的导入批次，并在写入或直接删除错误明细时更新统计 |

预约到书时，表结构只有书目级预约，没有副本条码字段。触发器把一本归还副本保留给对应书目的队首预约，超时过程再从同 ISBN 的保留副本中顺延一册。

## 接口清单与调用方式

输出参数可用 MySQL 会话变量接收，应用程序须使用参数化 `CALL`，避免拼接用户输入。

| 接口 | 参数 | 示例 |
|---|---|---|
| 借书 | 读者证号、条码、馆员工号；输出借阅号、结果码、说明 | `CALL sp_borrow('2026010101','BK000001','L002',@id,@code,@msg); SELECT @id,@code,@msg;` |
| 还书 | 条码；输出借阅号、罚款金额、结果码、说明 | `CALL sp_return('BK000001',@id,@fine,@code,@msg); SELECT @id,@fine,@code,@msg;` |
| 续借 | 读者证号、借阅号；输出新应还日、结果码、说明 | `CALL sp_renew('2026010101',1,@due,@code,@msg); SELECT @due,@code,@msg;` |
| 预约 | 读者证号、ISBN；输出预约号、队号、结果码、说明 | `CALL sp_reserve('2026010101','9787111213826',@id,@queue,@code,@msg); SELECT @id,@queue,@code,@msg;` |
| 缴纳罚款 | 罚款号、馆员工号；输出金额、结果码、说明 | `CALL sp_pay_fine(3,'L002',@amount,@code,@msg); SELECT @amount,@code,@msg;` |
| 清理超时预约 | 无输入参数 | `CALL sp_expire_reservations();`，网页入口为「统计」页按钮，JSON 接口为 `POST /api/reservations/expire` |
| 逾期查询 | 无输入参数 | `SELECT * FROM v_overdue_borrow ORDER BY due_date;` |
| 借阅统计 | 无输入参数 | `SELECT * FROM v_borrow_stat ORDER BY total_borrows DESC;` |
| 分类借阅汇总 | 无输入参数 | `CALL sp_category_borrow_summary();`，网页入口为「统计」，JSON 接口为 `GET /api/stats/category` |

主要业务结果码包括 `OK`、`READER_NOT_FOUND`、`READER_SUSPENDED`、`LOAN_LIMIT_REACHED`、`HAS_OVERDUE`、`FINE_LIMIT_REACHED`、`COPY_UNAVAILABLE`、`BOOK_RESERVED_FOR_QUEUE`、`ALREADY_OVERDUE`、`RENEW_LIMIT_REACHED` 和 `DUPLICATE_RESERVATION`。数据库级异常会回滚并通过 SQL 异常返回。

## 事务与并发控制

- 所有业务表使用 InnoDB。过程设定 `READ COMMITTED`，然后显式 `START TRANSACTION`、`COMMIT` 或 `ROLLBACK`。
- 借书先锁定书目，再锁定读者和副本。相同读者的并发借书会在读者行串行检查额度，相同书目的并发预约会在书目行串行分配队号。
- 还书、续借和罚款缴纳锁定对应业务记录。触发器写入的借阅、副本和罚款变化与调用过程处于同一事务中。
- `trg_borrow_before_insert` 也会阻止通过直接插入借阅记录绕过副本状态检查。应用账号的读写权限按实际页面和操作分配。
- 高并发下 InnoDB 可能检测到死锁并回滚其中一个事务。调用端应把死锁作为可重试错误，短暂等待后重新调用整个过程。

## 数据加载

`load_data.py` 使用 PyMySQL 和参数化插入语句，支持书目及读者 CSV。每行设保存点，失败行回滚后记录至 `data_load_error`，同一批次的有效行继续导入。CSV 表头模板见 `CSV模板/books_template.csv` 和 `CSV模板/readers_template.csv`。

```powershell
python -m pip install PyMySQL
python .\load_data.py books .\books.csv --host 127.0.0.1 --port 3306 --user library_csv --database campus_library
python .\load_data.py readers .\readers.csv --host 127.0.0.1 --port 3306 --user library_csv --database campus_library
```

省略 `--password` 时脚本会交互提示密码。书目导入前，`category_id` 必须已在 `category` 中。读者导入前，`type_id` 必须已在 `reader_type` 中。唯一键、外键和 CHECK 约束失败也会写入错误表。脚本退出码 `0` 表示全成功，`2` 表示部分行失败，`1` 表示批次无法完成。

### CSV 批次汇总

这项功能对应课堂 PPT 第 42～43 页的「触发器调用存储过程」。实际运行 `load_data.py` 时，失败行写入 `data_load_error`，`AFTER INSERT` 用 `NEW.run_id` 调用 `sp_update_load_errors`，在同一事务内把批次错误数加一。导入结束会查询这个汇总并显示成功和失败行数。使用 `DELETE` 清理某条错误日志时，`AFTER DELETE` 根据 `OLD.run_id` 减一。可在 Workbench 或 `mysql` 客户端查看真实批次与错误明细，按批次查明细复用 `(run_id, line_number)` 复合索引。单条删除执行 `AFTER DELETE`。删除整批由外键 `ON DELETE CASCADE` 清理该批次的错误明细，已经导入的书目和读者会保留。`ON UPDATE CASCADE` 保证管理员做批次标识迁移时明细同步。

从旧版升级前应结束正在运行的 CSV 导入。新版 `advanced.sql` 从已有明细生成历史批次的错误数，旧数据的成功数记为 `NULL`。导入账号需要目标表的插入权限、错误表的插入权限，以及批次表的插入、查询和更新权限。下面两条查询可以查看实际导入结果。

```sql
SELECT run_id, source_file, target_table, success_count, error_count
FROM data_load_batch
WHERE run_id = '换成导入结束时显示的批次号';
```

按批次查询失败行

```sql
SELECT run_id, source_file, line_number, target_table, error_message, raw_row, logged_at
FROM data_load_error
WHERE run_id = '换成导入结束时显示的批次号'
ORDER BY line_number;
```

## 权限与安全性

### 配置网页与 CSV 账号

先用安装账号执行 B、C 的安装脚本。接着在 `任务D` 目录用管理员数据库连接完成一次 D 的初始化。

```powershell
python -c "import db; db.bootstrap_if_needed()"
```

再用 MySQL 管理员账号执行 `运维/应用授权.sql`。它创建网页角色 `library_app_role` 和导入角色 `library_csv_role`，按应用真正执行的语句分配权限。分类编辑只授予 `UPDATE (category_name)`，网页调用统计和借阅过程需要 `EXECUTE`。导入角色可以写书目、读者和导入日志，并更新批次成功数。

若账号尚未创建，MySQL 8.0.18+ 可以用下面的语句生成随机密码。已有的账号可直接按实际主机名执行授权部分。启动 D 时指定网页账号的连接参数和 `LIB_DB_BOOTSTRAP=0`。

```sql
CREATE USER 'library_app'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
CREATE USER 'library_csv'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
GRANT 'library_app_role' TO 'library_app'@'localhost';
GRANT 'library_csv_role' TO 'library_csv'@'localhost';
SET DEFAULT ROLE 'library_app_role' TO 'library_app'@'localhost';
SET DEFAULT ROLE 'library_csv_role' TO 'library_csv'@'localhost';
SHOW GRANTS FOR 'library_app'@'localhost' USING 'library_app_role';
SHOW GRANTS FOR 'library_csv'@'localhost' USING 'library_csv_role';
```

停用某个实际数据库账号时，管理员可按需执行 `REVOKE 'library_csv_role' FROM 'library_csv'@'localhost';`，并结束该账号的既有连接。恢复角色后重新连接即可继续导入。

## 自测步骤

1. 执行 B 的建库、示例数据脚本和本目录 `advanced.sql`。
2. 查询两个业务视图并检查罚款函数。应还日当天归还为 `0.00`，`fn_calc_fine('2026-12-01','2026-12-04 09:00:00')` 为 `0.30`。
3. 用正常读者和在馆副本调用 `sp_borrow`，确认借阅记录新增且副本状态变为“借出”。再用相同条码借阅，应返回 `COPY_UNAVAILABLE`。
4. 对未逾期记录调用 `sp_return`，确认罚款为 `0.00` 且副本回到“在馆”。构造一笔逾期借阅归还，确认自动生成罚款。
5. 连续为同一读者借书至其类型上限，下一次借阅应返回 `LOAN_LIMIT_REACHED`。用有逾期记录或未缴罚款达到 10 元的读者验证借书拒绝。
6. 对无预约的未逾期记录续借，确认应还日顺延 30 天。添加有效预约后续借，应返回 `BOOK_HAS_RESERVATION`。
7. 所有副本借出后预约同一书目，确认队号递增。归还一册后队首变为“已到书”、副本变为“预约保留”。把到书时间设为 3 天前并调用 `sp_expire_reservations`，检查预约状态与副本分配。
8. 用格式正确和错误混合的 CSV 运行 `load_data.py`，确认有效行写入目标表，失败明细写入 `data_load_error`，并与 `data_load_batch` 的计数一致。
9. 在两个独立客户端同时对同一条码调用 `sp_borrow`，应只有一个调用返回 `OK`，另一个收到 `COPY_UNAVAILABLE`，且该条码最多只有一条未归还借阅。

## 功能与课堂 PPT 对照

| PPT 案例 | C 中执行的语句 | 操作入口 |
|---|---|---|
| 第 35～38 页，建库、写入与查询 | B 用 `CREATE DATABASE` 和 `CREATE TABLE` 建业务库。C 的 `load_data.py` 用参数化 `INSERT` 写入书目、读者和失败明细，用 `SAVEPOINT` 和 `ROLLBACK TO SAVEPOINT` 处理失败行 | 在 `任务C` 运行 CSV 导入命令 |
| 第 36、41 页，外键和索引 | `advanced.sql` 用 `ALTER TABLE` 建立批次外键，`ON DELETE CASCADE` 清理批次的错误明细。`(run_id, line_number)` 复合索引用于按批次查询错误行 | 在 Workbench 或 `mysql` 客户端查询、清理导入日志 |
| 第 39～40 页，创建和查询视图 | `advanced.sql` 用 `CREATE VIEW` 实现逾期查询与书目统计。分类汇总过程直接查询 `v_borrow_stat`，用 `GROUP BY`、`COUNT`、`SUM`、`AVG` 和 `HAVING` 统计 | 在 Workbench 执行下方的 `CALL`，也可打开 D 的「统计」 |
| 第 42～43 页，触发器调用存储过程 | 记录错误时，`AFTER INSERT` 触发器用 `NEW.run_id` 调用 `sp_update_load_errors`。直接删除错误明细时，`AFTER DELETE` 用 `OLD.run_id` 调用同一个过程 | 执行 CSV 导入或删除一条错误明细 |
| 第 44 页，备份恢复 | `backup_daily.ps1` 调用 `mysqldump`。 `运维/备份恢复.sql` 用 `SELECT … INTO OUTFILE`、`LOAD DATA INFILE` 恢复分类表，用 `LEFT JOIN` 和 `UNION ALL` 核对 | 系统管理员使用 D 的「备份与恢复」，或在 Workbench 运行单表备份恢复脚本 |
| 第 45～46 页，安全性和事务 | `运维/应用授权.sql` 给网页和 CSV 账号分配权限。C 的借书过程用 `READ COMMITTED` 和 `SELECT … FOR UPDATE` 控制并发。D 按登录角色设置会话隔离级别：系统管理员为 `REPEATABLE READ`，馆员和读者为 `READ COMMITTED` | 按上文配置数据库账号，登录应用或在 Workbench 调用借书过程 |

### 在 Workbench 查询分类借阅汇总

```sql
CALL campus_library.sp_category_borrow_summary();
```

过程定义在 `advanced.sql`。每个有借阅记录的分类返回一行，平均值也计入该分类内从未借出的书目。D 的统计页调用同一个过程。

### 在 Workbench 查看或清理导入错误

先用上文的批次查询确认批次号和错误编号。以下为两种独立操作，按需选中执行，每种操作都要替换要处理的批次号。清理的是导入日志，已入库的书目和读者会保留。

```sql
-- 清理单条错误，替换批次号和 error_id。
DELETE FROM campus_library.data_load_error
WHERE run_id = '填写实际批次号' AND error_id = 123;
```

```sql
-- 清理整批日志，外键自动删除该批次的错误明细。
DELETE FROM campus_library.data_load_batch
WHERE run_id = '填写实际批次号';
```

删除单条错误时由触发器更新错误数。外键级联删除会清理整批明细，MySQL 不会为这些级联删除逐行执行明细表的删除触发器。

### 第 4 章备份与恢复

**方式一 · 客户端工具。** 在 `任务C` 目录打开 PowerShell。若 MySQL 命令不在 PATH，把 `mysqldump` 和 `mysql` 换成 MySQL 安装目录中对应的 `bin` 下完整路径。下例在系统临时目录生成一份备份。恢复会重建实验库里的 `category` 表。

```powershell
$backupFile = Join-Path $env:TEMP ("library_category_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".sql")
mysqldump -u root -p --default-character-set=utf8mb4 --single-transaction --no-tablespaces "--result-file=$backupFile" campus_library category
if ($LASTEXITCODE -ne 0) { throw "备份失败" }
mysql -u root -p --default-character-set=utf8mb4 -e "CREATE DATABASE IF NOT EXISTS library_c_restore_lab CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
if ($LASTEXITCODE -ne 0) { throw "创建恢复实验库失败" }
$sourceFile = $backupFile.Replace('\', '/')
mysql -u root -p --default-character-set=utf8mb4 library_c_restore_lab -e "source $sourceFile"
if ($LASTEXITCODE -ne 0) { throw "恢复失败" }
```

**方式二 · SQL 导入导出。** 先运行 `SHOW VARIABLES LIKE 'secure_file_priv'`，按数据库服务器允许的目录调整 `运维/备份恢复.sql` 中两处文件路径，并使用有 `FILE` 权限的账号。文件名需要是新的。样例路径对应 Windows MySQL 8.0 的 Uploads 目录。

用客户端工具恢复后，选中执行 `运维/备份恢复.sql` 的第 2 部分。用 SQL 方式可在确认路径后执行整份文件，末尾会直接核对。样例预期两边各 8 行、结果 `PASS`。若有差异会显示缺行、多行或名称变化。

### 网页手动备份与恢复

以系统管理员登录 D，打开「备份与恢复」。点击「立即备份」时，D 调用 `mysqldump` 导出表结构、数据、视图、存储过程、函数、触发器和事件，默认保存到 `%LOCALAPPDATA%\CampusLibrary\Backups`。`LIB_DB_BACKUP_DIR` 可指定其他目录。

选择备份并点击「恢复备份」后，D 先在临时库验证文件，再备份当前数据并导入所选文件覆盖业务库。C 的 `运维/恢复核对.sql` 用于核对恢复后的核心表。恢复成功后重新登录即可使用恢复后的数据。

网页操作需要 MySQL 客户端工具 `mysqldump` 和 `mysql`。默认使用 D 的数据库连接配置。若网页数据库账号权限受限，启动 D 时可通过 `LIB_DB_MAINTENANCE_USER` 和 `LIB_DB_MAINTENANCE_PASSWORD` 配置维护账号。维护账号需能导出数据、创建与删除试恢复库、重建业务库对象、读取 `mysql.procs_priv` 和恢复例程授权。恢复期间 D 的当前进程暂停处理其他业务请求。使用独立客户端或多个应用进程时，先停止其他写入。

也可以在任务 C 目录运行 `backup_daily.ps1` 手动备份一次。该脚本使用 `mysql_config_editor` 配置的 `library_backup` 登录路径。


### 第 5 章授权与事务

网页和导入账号的实际授权见 `运维/应用授权.sql` 与上文的账号配置步骤。通过 `SHOW GRANTS` 可查看授予账号的角色和权限，停用导入账号时可用 `REVOKE` 收回角色。

D 在新建数据库连接时会按当前登录角色设置会话隔离级别：系统管理员使用 `REPEATABLE READ`，馆员和读者使用 `READ COMMITTED`。C 的借书、还书等存储过程在自己的事务中显式设置 `READ COMMITTED`，并用行锁维护借还操作的一致性；读者 1 借还后副本状态和可借数量发生变化，读者 2 刷新页面时会读取到同步后的最新已提交数据。

```sql
SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;  -- 系统管理员
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;   -- 馆员和读者
```

### MySQL 8.0.45 实测结果

- 使用新版 D 的统计页查询分类汇总，接口返回书目数、总借阅次数和平均借阅次数。
- CSV 导入成功写入 1 条书目并记录 2 条失败明细。删除单条明细后错误数减一，删除整批时剩余明细被级联清理，已导入的书目仍可查询。
- 图书分类表使用客户端工具和 SQL 导入导出两种方式，均恢复了样例库的 8 条记录并通过逐条核对。
- 受限网页账号可以修改分类名，尝试改分类编号时被拒绝。收回导入角色后，导入被拒绝。实测 D 登录角色中管理员的会话隔离级别为可重复读，馆员和读者为读已提交；同时登录两个读者账号，其中一个借书后，另一个刷新页面看到的副本状态和可借数量已同步更新。

## 与 A/B 成果的规则对齐

规则取自 A 阶段业务调研和需求规格说明书，表名、字段名以 B 阶段冻结的 `schema.sql` 为准。借期按读者类型取值；被至少两人有效预约的书目借期缩至 14 天；续借按需求规格说明书固定顺延 30 天；逾期罚款为每天 0.10 元；未缴罚款累计达到 10 元停借；有有效预约的书目不能续借。A 阶段把“每表 5–10 条”与读者类型表的设计范围分开处理，代码不改变 B 表结构。
