-- 校园图书借阅管理系统 C 阶段高级 SQL
-- 适用 MySQL 8.0.16+，须先执行任务 B 的 schema.sql 和 sample_data.sql。
-- 存储过程内部自行开启事务，调用方请勿在另一个事务中调用。

USE campus_library;
SET NAMES utf8mb4;

-- 已有业务库只补催还时间字段，保留已有借阅数据和催还时间。
SET @borrow_reminder_ddl = IF(
    EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'borrow_record'
          AND COLUMN_NAME = 'last_reminded_at'
    ),
    'DO 0',
    'ALTER TABLE borrow_record ADD COLUMN last_reminded_at DATETIME(6) NULL COMMENT ''最近催还时间'''
);
PREPARE borrow_reminder_stmt FROM @borrow_reminder_ddl;
EXECUTE borrow_reminder_stmt;
DEALLOCATE PREPARE borrow_reminder_stmt;
SET @borrow_reminder_ddl = NULL;

-- ---------- 可重复安装 ----------
DROP EVENT IF EXISTS evt_reservation_timeout;
DROP TRIGGER IF EXISTS trg_load_error_before_insert;
DROP TRIGGER IF EXISTS trg_load_error_insert;
DROP TRIGGER IF EXISTS trg_load_error_delete;
DROP PROCEDURE IF EXISTS sp_update_load_errors;
DROP PROCEDURE IF EXISTS sp_category_borrow_summary;
DROP PROCEDURE IF EXISTS sp_update_overdue_reader_name;
DROP PROCEDURE IF EXISTS sp_record_overdue_reminder;
DROP TRIGGER IF EXISTS trg_borrow_before_insert;
DROP TRIGGER IF EXISTS trg_borrow_after_insert;
DROP TRIGGER IF EXISTS trg_return_after_update;
DROP TRIGGER IF EXISTS trg_fine_after_insert;
DROP TRIGGER IF EXISTS trg_fine_after_update;
DROP PROCEDURE IF EXISTS sp_borrow;
DROP PROCEDURE IF EXISTS sp_return;
DROP PROCEDURE IF EXISTS sp_renew;
DROP PROCEDURE IF EXISTS sp_reserve;
DROP PROCEDURE IF EXISTS sp_pay_fine;
DROP PROCEDURE IF EXISTS sp_approve_reservation;
DROP PROCEDURE IF EXISTS sp_reject_reservation;
DROP PROCEDURE IF EXISTS sp_expire_reservations;
DROP FUNCTION IF EXISTS fn_calc_fine;
-- 从曾安装过 4 个函数的旧版升级时清理这三个查询函数。
DROP FUNCTION IF EXISTS fn_reader_active_loans;
DROP FUNCTION IF EXISTS fn_reader_unpaid_fine;
DROP FUNCTION IF EXISTS fn_book_available_copies;
-- 清理旧版分类汇总视图，分类统计直接查询书目视图。
DROP VIEW IF EXISTS v_category_borrow_stat;
DROP VIEW IF EXISTS v_overdue_borrow;
DROP VIEW IF EXISTS v_borrow_stat;

-- 错误行审计表不修改 B 阶段冻结的 9 张业务表。
CREATE TABLE IF NOT EXISTS data_load_error (
    error_id       BIGINT       NOT NULL AUTO_INCREMENT,
    run_id         CHAR(36)     NOT NULL,
    source_file    VARCHAR(255) NOT NULL,
    line_number    INT          NOT NULL,
    target_table   VARCHAR(32)  NOT NULL,
    error_message  VARCHAR(1000) NOT NULL,
    raw_row        JSON         NOT NULL,
    logged_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (error_id),
    KEY idx_load_error_run (run_id, line_number),
    CONSTRAINT chk_load_error_line CHECK (line_number > 1)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='CSV 数据加载失败行审计表';

-- 汇总按导入批次保存。旧日志只包含失败行，旧批次的成功数保留 NULL。
CREATE TABLE IF NOT EXISTS data_load_batch (
    run_id        CHAR(36)     NOT NULL,
    source_file   VARCHAR(255) NOT NULL,
    target_table  VARCHAR(32)  NOT NULL,
    success_count BIGINT UNSIGNED NULL,
    error_count   BIGINT UNSIGNED NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='CSV 导入批次汇总';

INSERT INTO data_load_batch (run_id, source_file, target_table, error_count)
SELECT previous_run.run_id, previous_run.source_file, previous_run.target_table, previous_run.error_count
FROM (
    SELECT run_id, MIN(source_file) AS source_file, MIN(target_table) AS target_table,
           COUNT(*) AS error_count
    FROM data_load_error
    GROUP BY run_id
) AS previous_run
ON DUPLICATE KEY UPDATE error_count = previous_run.error_count;

-- 已回填历史批次，旧版也可升级到同样的级联外键。
SET @load_error_fk_ddl = IF(
    EXISTS (
        SELECT 1 FROM information_schema.REFERENTIAL_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = 'data_load_error'
          AND CONSTRAINT_NAME = 'fk_data_load_error_batch'
    ),
    'DO 0',
    'ALTER TABLE data_load_error ADD CONSTRAINT fk_data_load_error_batch FOREIGN KEY (run_id) REFERENCES data_load_batch (run_id) ON DELETE CASCADE ON UPDATE CASCADE'
);
PREPARE load_error_fk FROM @load_error_fk_ddl;
EXECUTE load_error_fk;
DEALLOCATE PREPARE load_error_fk;
SET @load_error_fk_ddl = NULL;

DELIMITER $$

-- 使用批次行上的原子增减，多个错误写入同一批次时不会覆盖对方的计数。
-- 过程由触发器调用，和写入错误明细处在同一事务中。
CREATE PROCEDURE sp_update_load_errors(
    IN p_run_id CHAR(36), IN p_change TINYINT
)
SQL SECURITY DEFINER
BEGIN
    UPDATE data_load_batch
    SET error_count = error_count + p_change
    WHERE run_id = p_run_id;
END$$

-- 兼容直接写旧版错误日志的调用方，先准备外键引用的批次。
CREATE TRIGGER trg_load_error_before_insert
BEFORE INSERT ON data_load_error
FOR EACH ROW
BEGIN
    INSERT INTO data_load_batch (run_id, source_file, target_table)
    VALUES (NEW.run_id, NEW.source_file, NEW.target_table)
    ON DUPLICATE KEY UPDATE run_id = data_load_batch.run_id;
END$$

CREATE TRIGGER trg_load_error_insert
AFTER INSERT ON data_load_error
FOR EACH ROW
BEGIN
    CALL sp_update_load_errors(NEW.run_id, 1);
END$$

CREATE TRIGGER trg_load_error_delete
AFTER DELETE ON data_load_error
FOR EACH ROW
BEGIN
    CALL sp_update_load_errors(OLD.run_id, -1);
END$$

-- FN_计算罚款：不足一天不计，金额精确到分。
CREATE FUNCTION fn_calc_fine(p_due_date DATE, p_return_date DATETIME)
RETURNS DECIMAL(6,2)
DETERMINISTIC
NO SQL
SQL SECURITY INVOKER
BEGIN
    DECLARE v_late_days INT DEFAULT 0;
    IF p_due_date IS NULL OR p_return_date IS NULL THEN
        RETURN 0.00;
    END IF;
    SET v_late_days = GREATEST(DATEDIFF(DATE(p_return_date), p_due_date), 0);
    RETURN CAST(v_late_days * 0.10 AS DECIMAL(6,2));
END$$

-- 逾期视图同时展示已逾期未还记录和应还日已过的当前借阅。
CREATE VIEW v_overdue_borrow AS
SELECT br.borrow_id, r.reader_id, r.reader_no, r.name AS reader_name,
       bc.barcode, b.isbn, b.title, br.borrow_date, br.due_date,
       DATEDIFF(CURDATE(), br.due_date) AS overdue_days,
       fn_calc_fine(br.due_date, NOW()) AS accrued_fine,
       br.librarian_id, br.last_reminded_at
FROM borrow_record AS br
JOIN reader AS r ON r.reader_id = br.reader_id
JOIN book_copy AS bc ON bc.barcode = br.barcode
JOIN book AS b ON b.isbn = bc.isbn
WHERE br.status = '借出' AND br.due_date < CURDATE();

-- 馆员联系读者后，通过逾期视图登记本次催还的时间。
CREATE PROCEDURE sp_record_overdue_reminder(
    IN p_borrow_id INT, OUT p_changed INT
)
MODIFIES SQL DATA
SQL SECURITY DEFINER
BEGIN
    UPDATE v_overdue_borrow
       SET last_reminded_at = CURRENT_TIMESTAMP(6)
     WHERE borrow_id = p_borrow_id;
    SET p_changed = ROW_COUNT();
END$$

-- 汇总每种书目的累计借阅量、当前在借量和副本可用量。
CREATE VIEW v_borrow_stat AS
SELECT b.isbn, b.title, b.author, c.category_id, c.category_name,
       COUNT(DISTINCT br.borrow_id) AS total_borrows,
       COUNT(DISTINCT CASE WHEN br.status = '借出' THEN br.borrow_id END) AS active_borrows,
       COUNT(DISTINCT CASE WHEN bc.status = '在馆' THEN bc.barcode END) AS available_copies
FROM book AS b
JOIN category AS c ON c.category_id = b.category_id
LEFT JOIN book_copy AS bc ON bc.isbn = b.isbn
LEFT JOIN borrow_record AS br ON br.barcode = bc.barcode
GROUP BY b.isbn, b.title, b.author, c.category_id, c.category_name;

-- D 的统计页和分类统计接口调用此过程。
CREATE PROCEDURE sp_category_borrow_summary()
    READS SQL DATA
BEGIN
    SELECT category_id, category_name,
           COUNT(*) AS title_count,
           SUM(total_borrows) AS borrow_count,
           ROUND(AVG(total_borrows), 2) AS avg_borrows_per_title
    FROM v_borrow_stat
    GROUP BY category_id, category_name
    HAVING SUM(total_borrows) > 0
    ORDER BY borrow_count DESC, category_id;
END$$

-- 防止绕过存储过程直接重复借出同一副本。
CREATE TRIGGER trg_borrow_before_insert
BEFORE INSERT ON borrow_record
FOR EACH ROW
BEGIN
    DECLARE v_copy_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_active_count INT DEFAULT 0;
    SELECT status INTO v_copy_status
      FROM book_copy WHERE barcode = NEW.barcode FOR UPDATE;
    IF NEW.status <> '借出' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '新借阅记录的状态必须为借出';
    END IF;
    IF v_copy_status IS NULL OR v_copy_status NOT IN ('在馆', '预约保留') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该副本当前不可借';
    END IF;
    SELECT COUNT(*) INTO v_active_count
      FROM borrow_record WHERE barcode = NEW.barcode AND status = '借出';
    IF v_active_count > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该副本已有未归还借阅记录';
    END IF;
END$$

-- TRG_借书：新增借阅记录后同步副本状态，并完成该读者已审核通过的预约。
CREATE TRIGGER trg_borrow_after_insert
AFTER INSERT ON borrow_record
FOR EACH ROW
BEGIN
    DECLARE v_isbn VARCHAR(20);
    DECLARE v_resv_id INT DEFAULT NULL;
    SELECT isbn INTO v_isbn FROM book_copy WHERE barcode = NEW.barcode;
    UPDATE book_copy SET status = '借出' WHERE barcode = NEW.barcode;
    SET v_resv_id = (SELECT resv_id FROM reservation
                      WHERE isbn = v_isbn AND reader_id = NEW.reader_id
                        AND status = '已通过'
                      ORDER BY queue_no LIMIT 1);
    IF v_resv_id IS NOT NULL THEN
        UPDATE reservation SET status = '已完成' WHERE resv_id = v_resv_id;
    END IF;
END$$

-- TRG_还书：归还时自动生成罚款，副本回到在馆，等待馆员审核预约后保留。
CREATE TRIGGER trg_return_after_update
AFTER UPDATE ON borrow_record
FOR EACH ROW
BEGIN
    DECLARE v_amount DECIMAL(6,2) DEFAULT 0.00;
    IF OLD.status = '借出' AND NEW.status = '已还' THEN
        SET v_amount = fn_calc_fine(NEW.due_date, NEW.return_date);
        IF v_amount > 0 THEN
            INSERT INTO fine (borrow_id, amount, fine_date, status, librarian_id)
            VALUES (NEW.borrow_id, v_amount, NEW.return_date, '未缴', NULL);
        END IF;
        UPDATE book_copy SET status = '在馆' WHERE barcode = NEW.barcode;
    END IF;
END$$

-- 罚款达到 10 元时停借。罚款结清后，如果读者没有逾期未还记录则恢复正常。
CREATE TRIGGER trg_fine_after_insert
AFTER INSERT ON fine
FOR EACH ROW
BEGIN
    DECLARE v_reader_id INT;
    DECLARE v_unpaid DECIMAL(10,2) DEFAULT 0.00;
    SELECT reader_id INTO v_reader_id FROM borrow_record WHERE borrow_id = NEW.borrow_id;
    SELECT COALESCE(SUM(f.amount), 0) INTO v_unpaid
      FROM fine AS f
      JOIN borrow_record AS br ON br.borrow_id = f.borrow_id
     WHERE br.reader_id = v_reader_id AND f.status = '未缴';
    IF v_unpaid >= 10.00 THEN
        UPDATE reader SET status = '停借' WHERE reader_id = v_reader_id AND status = '正常';
    END IF;
END$$

CREATE TRIGGER trg_fine_after_update
AFTER UPDATE ON fine
FOR EACH ROW
BEGIN
    DECLARE v_reader_id INT;
    DECLARE v_unpaid DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_overdue_count INT DEFAULT 0;
    IF OLD.status = '未缴' AND NEW.status = '已缴' THEN
        SELECT reader_id INTO v_reader_id FROM borrow_record WHERE borrow_id = NEW.borrow_id;
        SELECT COALESCE(SUM(f.amount), 0) INTO v_unpaid
          FROM fine AS f
          JOIN borrow_record AS br ON br.borrow_id = f.borrow_id
         WHERE br.reader_id = v_reader_id AND f.status = '未缴';
        SELECT COUNT(*) INTO v_overdue_count
          FROM borrow_record
         WHERE reader_id = v_reader_id AND status = '借出' AND due_date < CURDATE();
        IF v_unpaid < 10.00 AND v_overdue_count = 0 THEN
            UPDATE reader SET status = '正常' WHERE reader_id = v_reader_id AND status = '停借';
        END IF;
    END IF;
END$$

-- SP_借书：按书目、读者、副本的顺序加锁，避免并发超借和重复借出。
CREATE PROCEDURE sp_borrow(
    IN p_reader_no VARCHAR(20), IN p_barcode VARCHAR(20), IN p_librarian_id VARCHAR(20),
    OUT p_borrow_id INT, OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_reader_id INT DEFAULT NULL;
    DECLARE v_type_id INT DEFAULT NULL;
    DECLARE v_reader_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_librarian_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_isbn VARCHAR(20) DEFAULT NULL;
    DECLARE v_copy_isbn VARCHAR(20) DEFAULT NULL;
    DECLARE v_copy_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_max_books INT DEFAULT 0;
    DECLARE v_loan_days INT DEFAULT 0;
    DECLARE v_active_count INT DEFAULT 0;
    DECLARE v_overdue_count INT DEFAULT 0;
    DECLARE v_unpaid DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_queue_count INT DEFAULT 0;
    DECLARE v_first_reader INT DEFAULT NULL;
    DECLARE v_has_ready_reservation INT DEFAULT 0;
    DECLARE v_due_days INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET p_borrow_id = NULL, p_result_code = 'ERROR', p_message = '借书失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    -- 先用非锁定读定位记录，再按书目、读者、副本的顺序加排他锁。
    SELECT reader_id INTO v_reader_id FROM reader WHERE reader_no = p_reader_no;
    IF v_reader_id IS NULL THEN
        SET p_result_code = 'READER_NOT_FOUND', p_message = '读者证号不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT isbn INTO v_isbn FROM book_copy WHERE barcode = p_barcode;
    IF v_isbn IS NULL THEN
        SET p_result_code = 'COPY_NOT_FOUND', p_message = '副本条码不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT isbn INTO v_isbn FROM book WHERE isbn = v_isbn FOR UPDATE;
    SELECT status, type_id INTO v_reader_status, v_type_id
      FROM reader WHERE reader_id = v_reader_id AND reader_no = p_reader_no FOR UPDATE;
    IF v_reader_status IS NULL THEN
        SET p_result_code = 'READER_NOT_FOUND', p_message = '读者证号不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SET v_librarian_role = (SELECT role FROM librarian WHERE librarian_id = p_librarian_id LIMIT 1);
    IF v_librarian_role IS NULL THEN
        SET p_result_code = 'LIBRARIAN_NOT_FOUND', p_message = '经办馆员不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT isbn, status INTO v_copy_isbn, v_copy_status
      FROM book_copy WHERE barcode = p_barcode FOR UPDATE;
    IF v_copy_isbn IS NULL OR v_copy_isbn <> v_isbn THEN
        SET p_result_code = 'COPY_NOT_FOUND', p_message = '副本条码不存在或对应书目已变更';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_reader_status <> '正常' THEN
        SET p_result_code = 'READER_SUSPENDED', p_message = '读者账户状态不允许借书';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT max_books, loan_days INTO v_max_books, v_loan_days
      FROM reader_type WHERE type_id = v_type_id;
    SELECT COUNT(*) INTO v_active_count
      FROM borrow_record WHERE reader_id = v_reader_id AND status = '借出';
    IF v_active_count >= v_max_books THEN
        SET p_result_code = 'LOAN_LIMIT_REACHED', p_message = '已达到该读者类型的可借册数上限';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_overdue_count
      FROM borrow_record WHERE reader_id = v_reader_id AND status = '借出' AND due_date < CURDATE();
    IF v_overdue_count > 0 THEN
        SET p_result_code = 'HAS_OVERDUE', p_message = '存在逾期未还图书';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO v_unpaid
      FROM fine f JOIN borrow_record br ON br.borrow_id = f.borrow_id
     WHERE br.reader_id = v_reader_id AND f.status = '未缴';
    IF v_unpaid >= 10.00 THEN
        SET p_result_code = 'FINE_LIMIT_REACHED', p_message = '未缴罚款累计达到 10 元';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_queue_count
      FROM reservation WHERE isbn = v_isbn AND status IN ('待审核', '已通过');
    SET v_first_reader = (SELECT reader_id FROM reservation
                           WHERE isbn = v_isbn AND status IN ('待审核', '已通过')
                           ORDER BY queue_no LIMIT 1);
    SELECT COUNT(*) INTO v_has_ready_reservation
      FROM reservation WHERE isbn = v_isbn AND reader_id = v_reader_id AND status = '已通过';
    IF v_copy_status NOT IN ('在馆', '预约保留') THEN
        SET p_result_code = 'COPY_UNAVAILABLE', p_message = '该副本已借出';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_copy_status = '预约保留' AND v_has_ready_reservation = 0 THEN
        SET p_result_code = 'COPY_RESERVED', p_message = '该副本已为预约读者保留';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_has_ready_reservation = 0 AND EXISTS (
        SELECT 1 FROM reservation
         WHERE isbn = v_isbn AND reader_id = v_reader_id AND status = '待审核'
    ) THEN
        SET p_result_code = 'RESERVATION_NOT_APPROVED', p_message = '该读者的预约尚未审核通过，请等待馆员处理';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_queue_count > 0 AND v_first_reader <> v_reader_id AND v_has_ready_reservation = 0 THEN
        SET p_result_code = 'BOOK_RESERVED_FOR_QUEUE', p_message = '该书目有更早的有效预约';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_queue_count >= 2 THEN
        SET v_due_days = 14;
    ELSE
        SET v_due_days = v_loan_days;
    END IF;
    INSERT INTO borrow_record
        (reader_id, barcode, borrow_date, due_date, renew_count, status, librarian_id)
    VALUES
        (v_reader_id, p_barcode, NOW(), DATE_ADD(CURDATE(), INTERVAL v_due_days DAY), 0, '借出', p_librarian_id);
    SET p_borrow_id = LAST_INSERT_ID();
    COMMIT;
    SET p_result_code = 'OK', p_message = CONCAT('借书成功，应还日期 ', DATE_FORMAT(DATE_ADD(CURDATE(), INTERVAL v_due_days DAY), '%Y-%m-%d'));
END$$

-- SP_还书：TRG_还书在同一事务内计算罚款并分配预约保留副本。
CREATE PROCEDURE sp_return(
    IN p_barcode VARCHAR(20), OUT p_borrow_id INT,
    OUT p_fine_amount DECIMAL(6,2), OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_return_time DATETIME DEFAULT NOW();
    DECLARE v_due_date DATE DEFAULT NULL;
    DECLARE v_loan_status VARCHAR(10) DEFAULT NULL;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_borrow_id = NULL, p_fine_amount = 0.00, p_result_code = 'ERROR', p_message = '还书失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    -- 先用非锁定读定位借阅，再按主键加排他锁并重新检查状态。
    SELECT borrow_id INTO p_borrow_id FROM borrow_record
      WHERE barcode = p_barcode AND status = '借出'
      ORDER BY borrow_date DESC LIMIT 1;
    IF p_borrow_id IS NULL THEN
        SET p_result_code = 'ACTIVE_LOAN_NOT_FOUND', p_message = '该副本没有未归还借阅记录';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT due_date, status INTO v_due_date, v_loan_status
      FROM borrow_record WHERE borrow_id = p_borrow_id FOR UPDATE;
    IF v_loan_status IS NULL OR v_loan_status <> '借出' THEN
        SET p_result_code = 'ACTIVE_LOAN_NOT_FOUND', p_message = '该副本没有未归还借阅记录';
        ROLLBACK; LEAVE main;
    END IF;
    UPDATE borrow_record
       SET return_date = v_return_time, status = '已还'
     WHERE borrow_id = p_borrow_id;
    SET p_fine_amount = COALESCE((SELECT amount FROM fine WHERE borrow_id = p_borrow_id LIMIT 1), 0.00);
    COMMIT;
    SET p_result_code = 'OK';
    SET p_message = IF(p_fine_amount > 0,
        CONCAT('还书成功，应缴罚款 ', FORMAT(p_fine_amount, 2), ' 元'), '还书成功，无逾期罚款');
END$$

-- SP_续借：沿用 A 阶段明确的 30 天顺延规则。
CREATE PROCEDURE sp_renew(
    IN p_reader_no VARCHAR(20), IN p_borrow_id INT,
    OUT p_new_due_date DATE, OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_reader_id INT DEFAULT NULL;
    DECLARE v_type_id INT DEFAULT NULL;
    DECLARE v_owner_reader_id INT DEFAULT NULL;
    DECLARE v_reader_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_barcode VARCHAR(20) DEFAULT NULL;
    DECLARE v_isbn VARCHAR(20) DEFAULT NULL;
    DECLARE v_due_date DATE DEFAULT NULL;
    DECLARE v_renew_count INT DEFAULT 0;
    DECLARE v_max_renew INT DEFAULT 0;
    DECLARE v_reader_overdue_count INT DEFAULT 0;
    DECLARE v_unpaid DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_overdue_count INT DEFAULT 0;
    DECLARE v_reserved_count INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_new_due_date = NULL, p_result_code = 'ERROR', p_message = '续借失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    SET v_reader_id = (SELECT reader_id FROM reader WHERE reader_no = p_reader_no LIMIT 1);
    IF v_reader_id IS NULL THEN
        SET p_result_code = 'READER_NOT_FOUND', p_message = '读者证号不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SET v_barcode = (SELECT barcode FROM borrow_record WHERE borrow_id = p_borrow_id LIMIT 1);
    IF v_barcode IS NULL THEN
        SET p_result_code = 'LOAN_NOT_FOUND', p_message = '借阅记录不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SET v_isbn = (SELECT isbn FROM book_copy WHERE barcode = v_barcode LIMIT 1);
    SELECT isbn INTO v_isbn FROM book WHERE isbn = v_isbn FOR UPDATE;
    SELECT status, type_id INTO v_reader_status, v_type_id
      FROM reader WHERE reader_id = v_reader_id FOR UPDATE;
    SELECT reader_id, due_date, renew_count INTO v_owner_reader_id, v_due_date, v_renew_count
      FROM borrow_record WHERE borrow_id = p_borrow_id FOR UPDATE;
    IF v_owner_reader_id <> v_reader_id THEN
        SET p_result_code = 'NOT_LOAN_OWNER', p_message = '该借阅记录不属于当前读者';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_reader_status <> '正常' THEN
        SET p_result_code = 'READER_SUSPENDED', p_message = '读者账户状态不允许续借';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_reader_overdue_count
      FROM borrow_record
     WHERE reader_id = v_reader_id AND status = '借出' AND due_date < CURDATE();
    IF v_reader_overdue_count > 0 THEN
        SET p_result_code = 'HAS_OVERDUE', p_message = '存在逾期未还图书，不能续借';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COALESCE(SUM(f.amount), 0) INTO v_unpaid
      FROM fine AS f
      JOIN borrow_record AS br ON br.borrow_id = f.borrow_id
     WHERE br.reader_id = v_reader_id AND f.status = '未缴';
    IF v_unpaid >= 10.00 THEN
        SET p_result_code = 'FINE_LIMIT_REACHED', p_message = '未缴罚款累计达到 10 元';
        ROLLBACK; LEAVE main;
    END IF;
    IF (SELECT status FROM borrow_record WHERE borrow_id = p_borrow_id) <> '借出' THEN
        SET p_result_code = 'LOAN_CLOSED', p_message = '该借阅记录已经归还';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_due_date < CURDATE() THEN
        SET p_result_code = 'ALREADY_OVERDUE', p_message = '逾期图书不能续借';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT max_renew INTO v_max_renew FROM reader_type WHERE type_id = v_type_id;
    IF v_renew_count >= v_max_renew THEN
        SET p_result_code = 'RENEW_LIMIT_REACHED', p_message = '续借次数已达上限';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_reserved_count FROM reservation
     WHERE isbn = v_isbn AND status IN ('待审核', '已通过');
    IF v_reserved_count > 0 THEN
        SET p_result_code = 'BOOK_HAS_RESERVATION', p_message = '该书目存在有效预约，不能续借';
        ROLLBACK; LEAVE main;
    END IF;
    UPDATE borrow_record
       SET due_date = DATE_ADD(due_date, INTERVAL 30 DAY), renew_count = renew_count + 1
     WHERE borrow_id = p_borrow_id;
    SELECT due_date INTO p_new_due_date FROM borrow_record WHERE borrow_id = p_borrow_id;
    COMMIT;
    SET p_result_code = 'OK', p_message = CONCAT('续借成功，新应还日期 ', DATE_FORMAT(p_new_due_date, '%Y-%m-%d'));
END$$

-- SP_预约：锁定书目行以串行分配 queue_no，避免并发产生重复队号。
CREATE PROCEDURE sp_reserve(
    IN p_reader_no VARCHAR(20), IN p_isbn VARCHAR(20),
    OUT p_resv_id INT, OUT p_queue_no INT,
    OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_reader_id INT DEFAULT NULL;
    DECLARE v_reader_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_available_count INT DEFAULT 0;
    DECLARE v_active_count INT DEFAULT 0;
    DECLARE v_overdue_count INT DEFAULT 0;
    DECLARE v_unpaid DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_next_queue INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_resv_id = NULL, p_queue_no = NULL, p_result_code = 'ERROR', p_message = '预约失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    IF NOT EXISTS (SELECT 1 FROM book WHERE isbn = p_isbn) THEN
        SET p_result_code = 'BOOK_NOT_FOUND', p_message = 'ISBN 不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT isbn INTO p_isbn FROM book WHERE isbn = p_isbn FOR UPDATE;
    SET v_reader_id = (SELECT reader_id FROM reader WHERE reader_no = p_reader_no LIMIT 1);
    IF v_reader_id IS NULL THEN
        SET p_result_code = 'READER_NOT_FOUND', p_message = '读者证号不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT status INTO v_reader_status FROM reader WHERE reader_id = v_reader_id FOR UPDATE;
    IF v_reader_status <> '正常' THEN
        SET p_result_code = 'READER_SUSPENDED', p_message = '读者账户状态不允许预约';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_overdue_count FROM borrow_record
     WHERE reader_id = v_reader_id AND status = '借出' AND due_date < CURDATE();
    IF v_overdue_count > 0 THEN
        SET p_result_code = 'HAS_OVERDUE', p_message = '存在逾期未还图书';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COALESCE(SUM(f.amount), 0) INTO v_unpaid
      FROM fine AS f
      JOIN borrow_record AS br ON br.borrow_id = f.borrow_id
     WHERE br.reader_id = v_reader_id AND f.status = '未缴';
    IF v_unpaid >= 10.00 THEN
        SET p_result_code = 'FINE_LIMIT_REACHED', p_message = '未缴罚款累计达到 10 元';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_active_count FROM reservation
     WHERE reader_id = v_reader_id AND isbn = p_isbn AND status IN ('待审核', '已通过');
    IF v_active_count > 0 THEN
        SET p_result_code = 'DUPLICATE_RESERVATION', p_message = '该读者已有此书目的有效预约';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COUNT(*) INTO v_available_count FROM book_copy
     WHERE isbn = p_isbn AND status = '在馆';
    IF v_available_count > 0 THEN
        SET p_result_code = 'COPY_AVAILABLE', p_message = '当前有在馆副本，可直接借阅';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT COALESCE(MAX(queue_no), 0) + 1 INTO v_next_queue
      FROM reservation WHERE isbn = p_isbn;
    INSERT INTO reservation (reader_id, isbn, resv_date, queue_no, status)
    VALUES (v_reader_id, p_isbn, NOW(), v_next_queue, '待审核');
    SET p_resv_id = LAST_INSERT_ID(), p_queue_no = v_next_queue;
    COMMIT;
    SET p_result_code = 'OK',
        p_message = CONCAT('预约申请已提交，等待馆员审核，当前排队序号 ', p_queue_no,
                           '；3 个月内未审核通过将自动失败');
END$$

-- SP_缴纳罚款：补齐需求规格说明书中的罚款缴纳操作。
CREATE PROCEDURE sp_pay_fine(
    IN p_fine_id INT, IN p_librarian_id VARCHAR(20),
    OUT p_amount DECIMAL(6,2), OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_fine_found BOOLEAN DEFAULT TRUE;
    DECLARE v_librarian_role VARCHAR(10) DEFAULT NULL;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_fine_found = FALSE;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_amount = 0.00, p_result_code = 'ERROR', p_message = '缴费失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    SET v_librarian_role = (SELECT role FROM librarian WHERE librarian_id = p_librarian_id LIMIT 1);
    IF v_librarian_role IS NULL THEN
        SET p_result_code = 'LIBRARIAN_NOT_FOUND', p_message = '经办馆员不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT amount, status INTO p_amount, v_status
      FROM fine WHERE fine_id = p_fine_id FOR UPDATE;
    IF v_fine_found = FALSE THEN
        SET p_result_code = 'FINE_NOT_FOUND', p_message = '罚款记录不存在';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_status = '已缴' THEN
        SET p_result_code = 'ALREADY_PAID', p_message = '该罚款已缴纳';
        ROLLBACK; LEAVE main;
    END IF;
    UPDATE fine SET status = '已缴', pay_date = NOW(), librarian_id = p_librarian_id
     WHERE fine_id = p_fine_id;
    COMMIT;
    SET p_result_code = 'OK', p_message = CONCAT('缴费成功，金额 ', FORMAT(p_amount, 2), ' 元');
END$$

-- SP_审核通过预约：只处理待审核申请，通过时保留一本在馆副本，并开始 3 天借书期限。
CREATE PROCEDURE sp_approve_reservation(
    IN p_resv_id INT, IN p_librarian_id VARCHAR(20),
    OUT p_barcode VARCHAR(20), OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_librarian_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_found BOOLEAN DEFAULT TRUE;
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_isbn VARCHAR(20) DEFAULT NULL;
    DECLARE v_resv_date DATETIME DEFAULT NULL;
    DECLARE v_locked_isbn VARCHAR(20) DEFAULT NULL;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_found = FALSE;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_barcode = NULL, p_result_code = 'ERROR', p_message = '预约审核失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    SET v_librarian_role = (SELECT role FROM librarian WHERE librarian_id = p_librarian_id LIMIT 1);
    IF v_librarian_role IS NULL THEN
        SET p_result_code = 'LIBRARIAN_NOT_FOUND', p_message = '经办馆员不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT status, isbn, resv_date INTO v_status, v_isbn, v_resv_date
      FROM reservation WHERE resv_id = p_resv_id FOR UPDATE;
    IF v_found = FALSE THEN
        SET p_result_code = 'RESERVATION_NOT_FOUND', p_message = '预约记录不存在';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_status <> '待审核' THEN
        SET p_result_code = 'NOT_PENDING', p_message = '只能审核待审核的预约申请';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_resv_date < DATE_SUB(NOW(), INTERVAL 3 MONTH) THEN
        UPDATE reservation SET status = '已失败' WHERE resv_id = p_resv_id;
        COMMIT;
        SET p_result_code = 'RESERVATION_EXPIRED', p_message = '该预约申请已超过 3 个月未审核，已自动失败';
        LEAVE main;
    END IF;
    SELECT isbn INTO v_locked_isbn FROM book WHERE isbn = v_isbn FOR UPDATE;
    SET p_barcode = (SELECT barcode FROM book_copy
                      WHERE isbn = v_isbn AND status = '在馆'
                      ORDER BY in_date, barcode LIMIT 1);
    IF p_barcode IS NULL THEN
        SET p_result_code = 'NO_COPY_AVAILABLE', p_message = '当前没有在馆副本，暂时不能通过该预约';
        ROLLBACK; LEAVE main;
    END IF;
    UPDATE reservation
       SET status = '已通过', available_date = NOW()
     WHERE resv_id = p_resv_id;
    UPDATE book_copy SET status = '预约保留' WHERE barcode = p_barcode AND status = '在馆';
    COMMIT;
    SET p_result_code = 'OK',
        p_message = CONCAT('预约已通过，已保留副本 ', p_barcode, '，请读者 3 天内到馆借书登记');
END$$

-- SP_拒绝预约：只处理待审核申请，拒绝后释放申请，不占用副本。
CREATE PROCEDURE sp_reject_reservation(
    IN p_resv_id INT, IN p_librarian_id VARCHAR(20),
    OUT p_result_code VARCHAR(40), OUT p_message VARCHAR(255)
)
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_librarian_role VARCHAR(10) DEFAULT NULL;
    DECLARE v_found BOOLEAN DEFAULT TRUE;
    DECLARE v_status VARCHAR(10) DEFAULT NULL;
    DECLARE v_resv_date DATETIME DEFAULT NULL;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_found = FALSE;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET p_result_code = 'ERROR', p_message = '拒绝预约失败';
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    SET v_librarian_role = (SELECT role FROM librarian WHERE librarian_id = p_librarian_id LIMIT 1);
    IF v_librarian_role IS NULL THEN
        SET p_result_code = 'LIBRARIAN_NOT_FOUND', p_message = '经办馆员不存在';
        ROLLBACK; LEAVE main;
    END IF;
    SELECT status, resv_date INTO v_status, v_resv_date
      FROM reservation WHERE resv_id = p_resv_id FOR UPDATE;
    IF v_found = FALSE THEN
        SET p_result_code = 'RESERVATION_NOT_FOUND', p_message = '预约记录不存在';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_status <> '待审核' THEN
        SET p_result_code = 'NOT_PENDING', p_message = '只能处理待审核的预约申请';
        ROLLBACK; LEAVE main;
    END IF;
    IF v_resv_date < DATE_SUB(NOW(), INTERVAL 3 MONTH) THEN
        UPDATE reservation SET status = '已失败' WHERE resv_id = p_resv_id;
        COMMIT;
        SET p_result_code = 'RESERVATION_EXPIRED', p_message = '该预约申请已超过 3 个月未审核，已自动失败';
        LEAVE main;
    END IF;
    UPDATE reservation SET status = '已拒绝' WHERE resv_id = p_resv_id;
    COMMIT;
    SET p_result_code = 'OK', p_message = '已拒绝该预约申请';
END$$

-- 每小时清理：待审核超过 3 个月自动失败；已通过超过 3 天未借书自动失效并释放多保留副本。
CREATE PROCEDURE sp_expire_reservations()
SQL SECURITY DEFINER
main: BEGIN
    DECLARE v_done INT DEFAULT 0;
    DECLARE v_resv_id INT;
    DECLARE v_isbn VARCHAR(20);
    DECLARE v_locked_isbn VARCHAR(20);
    DECLARE v_barcode VARCHAR(20);
    DECLARE v_approved_count INT DEFAULT 0;
    DECLARE v_reserved_count INT DEFAULT 0;
    DECLARE v_release_count INT DEFAULT 0;
    DECLARE cur_expired CURSOR FOR
        SELECT resv_id, isbn FROM reservation
         WHERE status = '已通过'
           AND COALESCE(available_date, resv_date) < DATE_SUB(NOW(), INTERVAL 3 DAY)
         ORDER BY available_date, queue_no;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;
    SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
    START TRANSACTION;
    UPDATE reservation
       SET status = '已失败'
     WHERE status = '待审核'
       AND resv_date < DATE_SUB(NOW(), INTERVAL 3 MONTH);
    OPEN cur_expired;
    expire_loop: LOOP
        FETCH cur_expired INTO v_resv_id, v_isbn;
        IF v_done = 1 THEN LEAVE expire_loop; END IF;
        SELECT isbn INTO v_locked_isbn FROM book WHERE isbn = v_isbn FOR UPDATE;
        UPDATE reservation SET status = '已失效'
         WHERE resv_id = v_resv_id AND status = '已通过';
        SET v_approved_count = (SELECT COUNT(*) FROM reservation
                                 WHERE isbn = v_isbn AND status = '已通过');
        SET v_reserved_count = (SELECT COUNT(*) FROM book_copy
                                 WHERE isbn = v_isbn AND status = '预约保留');
        SET v_release_count = v_reserved_count - v_approved_count;
        WHILE v_release_count > 0 DO
            SET v_barcode = (SELECT barcode FROM book_copy
                              WHERE isbn = v_isbn AND status = '预约保留'
                              ORDER BY in_date, barcode LIMIT 1);
            IF v_barcode IS NULL THEN
                SET v_release_count = 0;
            ELSE
                UPDATE book_copy SET status = '在馆' WHERE barcode = v_barcode;
                SET v_release_count = v_release_count - 1;
            END IF;
        END WHILE;
    END LOOP;
    CLOSE cur_expired;
    COMMIT;
END$$

DELIMITER ;

-- MySQL 服务需开启全局 event_scheduler，事件才会按时运行。
CREATE EVENT evt_reservation_timeout
    ON SCHEDULE EVERY 1 HOUR
    ON COMPLETION PRESERVE
    ENABLE
    DO CALL sp_expire_reservations();

-- 常用验证查询示例
-- SELECT * FROM v_overdue_borrow ORDER BY due_date;
-- SELECT * FROM v_borrow_stat ORDER BY total_borrows DESC, title;
-- SELECT fn_calc_fine('2026-12-01', '2026-12-04 09:00:00');
