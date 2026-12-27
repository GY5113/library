-- 第 4 章：备份恢复与结果核对。
-- 使用 SQL 导入导出时可运行整份文件。用 mysqldump 恢复后只选中第 2 部分。

-- ===== 第 1 部分：SQL 导出与恢复 =====
-- 第 4 章，SQL 文件备份和恢复。先安装 B 的样例数据。
-- 先单独运行下面的 SHOW，路径要与服务器的 secure_file_priv 目录一致。
-- Windows 示例使用 MySQL 8.0 默认 Uploads 目录。改动路径时上下两处同步。
-- OUTFILE 不覆盖已有文件。再次运行前请改用新的文件名。
-- 需要服务器文件读写权限，且 secure_file_priv 不能为 NULL。

SHOW VARIABLES LIKE 'secure_file_priv';
SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS library_c_restore_lab
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE library_c_restore_lab;

-- @category-export
SELECT category_id, category_name
INTO OUTFILE 'C:/ProgramData/MySQL/MySQL Server 8.0/Uploads/library_c_category_demo.tsv'
CHARACTER SET utf8mb4
FIELDS TERMINATED BY '\t' ESCAPED BY '\\'
LINES TERMINATED BY '\n'
FROM campus_library.category
ORDER BY category_id;

DROP TABLE IF EXISTS category;
CREATE TABLE category LIKE campus_library.category;

-- @category-load
LOAD DATA INFILE 'C:/ProgramData/MySQL/MySQL Server 8.0/Uploads/library_c_category_demo.tsv'
INTO TABLE category
CHARACTER SET utf8mb4
FIELDS TERMINATED BY '\t' ESCAPED BY '\\'
LINES TERMINATED BY '\n'
(category_id, category_name);

-- ===== 第 2 部分：核对恢复结果 =====
-- 第 4 章，mysqldump 或 OUTFILE 恢复完成后运行。
-- 用二进制比较检查字段内容，连大小写及尾部空格也一起核对。
SELECT
    (SELECT COUNT(*) FROM campus_library.category) AS source_rows,
    (SELECT COUNT(*) FROM library_c_restore_lab.category) AS restored_rows;

-- @category-verify
WITH differences AS (
    SELECT 'missing' AS issue, src.category_id,
           src.category_name AS source_name, restored.category_name AS restored_name
    FROM campus_library.category AS src
    LEFT JOIN library_c_restore_lab.category AS restored
      ON CAST(restored.category_id AS BINARY) = CAST(src.category_id AS BINARY)
    WHERE restored.category_id IS NULL

    UNION ALL

    SELECT 'extra', restored.category_id, src.category_name, restored.category_name
    FROM library_c_restore_lab.category AS restored
    LEFT JOIN campus_library.category AS src
      ON CAST(src.category_id AS BINARY) = CAST(restored.category_id AS BINARY)
    WHERE src.category_id IS NULL

    UNION ALL

    SELECT 'different', src.category_id, src.category_name, restored.category_name
    FROM campus_library.category AS src
    JOIN library_c_restore_lab.category AS restored
      ON CAST(restored.category_id AS BINARY) = CAST(src.category_id AS BINARY)
    WHERE CAST(src.category_name AS BINARY) <> CAST(restored.category_name AS BINARY)
)
SELECT issue, category_id, source_name, restored_name, 'FAIL' AS restore_check
FROM differences
UNION ALL
SELECT 'identical', NULL, NULL, NULL, 'PASS'
WHERE NOT EXISTS (SELECT 1 FROM differences)
ORDER BY issue, category_id;
