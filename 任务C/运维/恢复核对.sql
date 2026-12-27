-- 试恢复和业务库恢复完成后，D 用此语句核对核心业务表可以读取。
SELECT
    DATABASE() AS restored_database,
    (SELECT COUNT(*) FROM book) AS book_count,
    (SELECT COUNT(*) FROM book_copy) AS copy_count,
    (SELECT COUNT(*) FROM reader) AS reader_count,
    (SELECT COUNT(*) FROM borrow_record) AS borrow_count;
