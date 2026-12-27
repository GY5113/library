-- 在安装 advanced.sql 和初始化 D 登录表后，由 MySQL 管理员执行。
-- 角色按应用实际访问授权，账号创建与绑定步骤见高级SQL功能清单。
USE campus_library;

CREATE ROLE IF NOT EXISTS 'library_app_role', 'library_csv_role';

GRANT SELECT ON campus_library.sys_user TO 'library_app_role';
GRANT SELECT ON campus_library.reader_type TO 'library_app_role';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_library.reader TO 'library_app_role';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_library.book TO 'library_app_role';
GRANT SELECT, INSERT, UPDATE, DELETE ON campus_library.book_copy TO 'library_app_role';
GRANT SELECT, INSERT, DELETE, UPDATE (category_name) ON campus_library.category TO 'library_app_role';
GRANT SELECT ON campus_library.borrow_record TO 'library_app_role';
GRANT SELECT, UPDATE (status, pay_date, librarian_id) ON campus_library.fine TO 'library_app_role';
GRANT SELECT ON campus_library.v_overdue_borrow TO 'library_app_role';
GRANT SELECT ON campus_library.v_borrow_stat TO 'library_app_role';
GRANT SELECT, DELETE ON campus_library.data_load_batch TO 'library_app_role';
GRANT SELECT (run_id, error_id, line_number, error_message), DELETE ON campus_library.data_load_error TO 'library_app_role';

GRANT EXECUTE ON FUNCTION campus_library.fn_calc_fine TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_borrow TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_return TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_renew TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_reserve TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_pay_fine TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_category_borrow_summary TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_record_overdue_reminder TO 'library_app_role';
GRANT EXECUTE ON PROCEDURE campus_library.sp_expire_reservations TO 'library_app_role';

GRANT INSERT ON campus_library.book TO 'library_csv_role';
GRANT INSERT ON campus_library.reader TO 'library_csv_role';
GRANT INSERT ON campus_library.data_load_error TO 'library_csv_role';
GRANT INSERT, SELECT (run_id, error_count), UPDATE (success_count)
ON campus_library.data_load_batch TO 'library_csv_role';
