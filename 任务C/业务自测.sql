-- C 阶段事务与业务回归测试。
-- 在执行前重置 B 阶段 schema.sql 和 sample_data.sql，再安装 advanced.sql。
-- 过程内部会提交事务，因此请在测试库中执行。借还用例会更新测试库样例数据。

USE campus_library;
SET NAMES utf8mb4;

-- 1. 函数边界与视图
SELECT fn_calc_fine('2026-12-01', '2026-12-01 23:59:59') AS same_day_fine;
SELECT fn_calc_fine('2026-12-01', '2026-12-04 09:00:00') AS three_day_fine;
SELECT COUNT(*) AS overdue_view_rows FROM v_overdue_borrow;
SELECT COUNT(*) AS statistic_book_rows FROM v_borrow_stat;

-- 2. 过程借书、重复借出拒绝、还书触发状态变化。
CALL sp_borrow('2025120302', 'BK000003', 'L002', @borrow_id, @code, @message);
SELECT 'borrow succeeds' AS test_case, @code AS result_code, @message AS result_message;
SELECT status AS copy_status_after_borrow FROM book_copy WHERE barcode = 'BK000003';
CALL sp_borrow('2025120302', 'BK000003', 'L002', @borrow_id_2, @code_2, @message_2);
SELECT 'duplicate copy rejected' AS test_case, @code_2 AS result_code;
CALL sp_return('BK000003', @returned_id, @fine_amount, @return_code, @return_message);
SELECT 'return succeeds' AS test_case, @fine_amount AS fine_amount, @return_code AS result_code;

-- 3. 被两人以上预约的书借期缩为 14 天。
-- BK000001 在样例数据中已借出，使用另一笔事务插入两条预约来形成热门书状态。
SET @next_queue = (SELECT COALESCE(MAX(queue_no), 0) + 1 FROM reservation WHERE isbn = '9787302629140');
INSERT INTO reservation (reader_id, isbn, resv_date, queue_no, status)
VALUES (4, '9787302629140', NOW(), @next_queue, '待审核'),
       (2, '9787302629140', NOW(), @next_queue + 1, '待审核');
CALL sp_borrow('2025120302', 'BK000003', 'L002', @hot_borrow_id, @hot_code, @hot_message);
SELECT 'hot title loan period' AS test_case, due_date, DATEDIFF(due_date, CURDATE()) AS loan_days
  FROM borrow_record WHERE borrow_id = @hot_borrow_id;

-- 4. 数据库异常的 CHECK/触发器验证。以下 INSERT 应被数据库拒绝。
-- 在客户端取消下一条语句的注释单独执行，预期 SQLSTATE 45000。
-- INSERT INTO borrow_record (reader_id, barcode, borrow_date, due_date, status, librarian_id)
-- VALUES (1, 'BK000002', NOW(), DATE_ADD(CURDATE(), INTERVAL 30 DAY), '借出', 'L002');

-- 5. 超时预约过程可重复调用。
CALL sp_expire_reservations();
SELECT resv_id, status, available_date FROM reservation ORDER BY isbn, queue_no;

-- 6. 逾期自动罚款、累计达线停借和缴费后恢复。
INSERT INTO borrow_record (reader_id, barcode, borrow_date, due_date, status, librarian_id)
VALUES (10, 'BK000001', DATE_SUB(NOW(), INTERVAL 120 DAY),
        DATE_SUB(CURDATE(), INTERVAL 110 DAY), '借出', 'L002');
SET @fine_test_borrow_id = LAST_INSERT_ID();
UPDATE borrow_record SET return_date = NOW(), status = '已还'
 WHERE borrow_id = @fine_test_borrow_id;
SELECT reader_id, status AS reader_status_after_fine FROM reader WHERE reader_id = 10;
SELECT fine_id, amount, status FROM fine WHERE borrow_id = @fine_test_borrow_id;
CALL sp_pay_fine(
    (SELECT fine_id FROM fine WHERE borrow_id = @fine_test_borrow_id),
    'L002', @paid_amount, @pay_code, @pay_message
);
SELECT @paid_amount AS paid_amount, @pay_code AS result_code, @pay_message AS result_message;
SELECT reader_id, status AS reader_status_after_payment FROM reader WHERE reader_id = 10;
