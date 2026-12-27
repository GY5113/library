-- ============================================================
-- 校园图书借阅管理系统 · 任务B 数据库逻辑结构设计
-- 文件：schema.sql（建库 / 建表 / 约束 / 索引）
-- 依据：任务A《需求规格说明书》《数据字典》《命名规范》《ER图设计》
-- 目标：MySQL 8.0.16+（CHECK 约束自 8.0.16 起真正生效），InnoDB，utf8mb4
-- 说明：执行本脚本将重建数据库 campus_library，请在空库或确认可重建时执行
-- ============================================================

SET NAMES utf8mb4;

DROP DATABASE IF EXISTS campus_library;
CREATE DATABASE campus_library
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_unicode_ci;
USE campus_library;

-- ------------------------------------------------------------
-- ER → 关系模式转换说明（9 实体 → 9 关系）
-- 1) reader_type / category / librarian / reader / book / book_copy：实体直接转表
-- 2) 借阅（读者 M:N 副本，带借出/应还等联系属性）→ 实体化为 borrow_record
--    外键：reader_id、barcode、librarian_id；1:N 联系以下外键实现
-- 3) 预约（读者 M:N 书目，带预约日期/排队序号）→ 实体化为 reservation
--    外键：reader_id、isbn；1:N 联系以下外键实现
-- 4) 罚款（弱实体，1:1 依附借阅）→ fine，borrow_id 同时为外键与唯一键
-- 5) 读者 N:1 读者类型 → reader.type_id；书目 N:1 分类 → book.category_id；
--    副本 N:1 书目 → book_copy.isbn
-- ------------------------------------------------------------

-- ------------------------------------------------------------
-- 1. 读者类型 reader_type（DS02，R01 额度规则数据化）
-- ------------------------------------------------------------
CREATE TABLE reader_type (
    type_id       INT          NOT NULL AUTO_INCREMENT COMMENT '类型编号 PK',
    type_name     VARCHAR(20)  NOT NULL                COMMENT '类型名称：本科生/研究生/教师',
    max_books     INT          NOT NULL                COMMENT '可借册数 R01',
    loan_days     INT          NOT NULL                COMMENT '借期天数 R02',
    max_renew     INT          NOT NULL DEFAULT 1      COMMENT '最大续借次数',
    PRIMARY KEY (type_id),
    CONSTRAINT uk_reader_type_type_name UNIQUE (type_name),
    CONSTRAINT chk_reader_type_max_books CHECK (max_books > 0),
    CONSTRAINT chk_reader_type_loan_days CHECK (loan_days > 0),
    CONSTRAINT chk_reader_type_max_renew CHECK (max_renew >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='读者类型表';

-- ------------------------------------------------------------
-- 2. 图书分类 category（DS04）
-- ------------------------------------------------------------
CREATE TABLE category (
    category_id    VARCHAR(10)  NOT NULL COMMENT '中图法分类号 PK',
    category_name  VARCHAR(50)  NOT NULL COMMENT '分类名称',
    PRIMARY KEY (category_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='图书分类表';

-- ------------------------------------------------------------
-- 3. 管理员 librarian（DS09，经办留痕 R09）
-- ------------------------------------------------------------
CREATE TABLE librarian (
    librarian_id  VARCHAR(20)  NOT NULL COMMENT '馆员工号 PK',
    name          VARCHAR(50)  NOT NULL COMMENT '馆员姓名',
    password      VARCHAR(100) NOT NULL COMMENT '登录密码（演示数据为哈希占位串）',
    role          VARCHAR(10)  NOT NULL DEFAULT '馆员' COMMENT '角色：馆员/系统管理员',
    PRIMARY KEY (librarian_id),
    CONSTRAINT chk_librarian_role CHECK (role IN ('馆员', '系统管理员'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='管理员表';

-- ------------------------------------------------------------
-- 4. 读者 reader（DS01，N:1 → reader.type_id）
-- ------------------------------------------------------------
CREATE TABLE reader (
    reader_id  INT         NOT NULL AUTO_INCREMENT COMMENT '读者编号 PK',
    reader_no  VARCHAR(20) NOT NULL                COMMENT '学号/工号 UK',
    name       VARCHAR(50) NOT NULL                COMMENT '读者姓名',
    gender     CHAR(1)     NULL                    COMMENT '性别 M/F',
    phone      VARCHAR(20) NULL                    COMMENT '联系电话',
    reg_date   DATE        NULL                    COMMENT '注册日期',
    status     VARCHAR(10) NOT NULL DEFAULT '正常'  COMMENT '账户状态：正常/停借/注销',
    type_id    INT         NOT NULL                COMMENT '读者类型 FK → reader_type.type_id',
    PRIMARY KEY (reader_id),
    CONSTRAINT uk_reader_reader_no UNIQUE (reader_no),
    CONSTRAINT chk_reader_gender CHECK (gender IN ('M', 'F')),
    CONSTRAINT chk_reader_status CHECK (status IN ('正常', '停借', '注销')),
    CONSTRAINT fk_reader_type FOREIGN KEY (type_id) REFERENCES reader_type (type_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='读者表';

-- ------------------------------------------------------------
-- 5. 书目 book（DS03，N:1 → book.category_id，ISBN 天然主键）
-- ------------------------------------------------------------
CREATE TABLE book (
    isbn          VARCHAR(20)   NOT NULL COMMENT 'ISBN PK（天然主键）',
    title         VARCHAR(100)  NOT NULL COMMENT '书名',
    author        VARCHAR(50)   NULL     COMMENT '作者',
    publisher     VARCHAR(50)   NULL     COMMENT '出版社',
    publish_year  YEAR          NULL     COMMENT '出版年份',
    price         DECIMAL(8,2)  NULL     COMMENT '定价（元）',
    category_id   VARCHAR(10)   NOT NULL COMMENT '分类号 FK → category.category_id',
    PRIMARY KEY (isbn),
    -- MySQL YEAR 类型实际范围为 1901~2155（数据字典写的 1900 无法存储，取下界 1901）
    CONSTRAINT chk_book_publish_year CHECK (publish_year BETWEEN 1901 AND 2155),
    CONSTRAINT chk_book_price CHECK (price >= 0),
    CONSTRAINT fk_book_category FOREIGN KEY (category_id) REFERENCES category (category_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='书目表';

-- ------------------------------------------------------------
-- 6. 馆藏副本 book_copy（DS05，N:1 → book_copy.isbn，R08 书目/副本分离）
-- ------------------------------------------------------------
CREATE TABLE book_copy (
    barcode  VARCHAR(20)  NOT NULL COMMENT '条形码 PK',
    isbn     VARCHAR(20)  NOT NULL COMMENT '所属书目 FK → book.isbn',
    in_date  DATE         NULL     COMMENT '入馆日期',
    status   VARCHAR(10)  NOT NULL DEFAULT '在馆' COMMENT '副本状态：在馆/借出/预约保留（R07）',
    PRIMARY KEY (barcode),
    CONSTRAINT chk_copy_status CHECK (status IN ('在馆', '借出', '预约保留')),
    CONSTRAINT fk_copy_book FOREIGN KEY (isbn) REFERENCES book (isbn) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='馆藏副本表';

-- ------------------------------------------------------------
-- 7. 借阅记录 borrow_record（DS06，读者×副本 M:N 联系实体化；1:N 外键实现）
--    经办馆员 1:N 用 librarian_id 外键实现（R09）
-- ------------------------------------------------------------
CREATE TABLE borrow_record (
    borrow_id     INT         NOT NULL AUTO_INCREMENT COMMENT '借阅编号 PK',
    reader_id     INT         NOT NULL                COMMENT '借书人 FK → reader.reader_id',
    barcode       VARCHAR(20) NOT NULL                COMMENT '借出副本 FK → book_copy.barcode',
    borrow_date   DATETIME    NOT NULL                COMMENT '借出日期时间',
    due_date      DATE        NOT NULL                COMMENT '应还日期 = 借出日期 + 借期',
    return_date   DATETIME    NULL                    COMMENT '归还日期时间；NULL 表示未还',
    renew_count   INT         NOT NULL DEFAULT 0      COMMENT '已续借次数',
    status        VARCHAR(10) NOT NULL DEFAULT '借出'  COMMENT '借阅状态：借出/已还',
    librarian_id  VARCHAR(20) NOT NULL                COMMENT '经办馆员 FK → librarian.librarian_id（R09）',
    PRIMARY KEY (borrow_id),
    CONSTRAINT chk_borrow_due CHECK (due_date > DATE(borrow_date)),
    CONSTRAINT chk_borrow_return CHECK (return_date IS NULL OR return_date >= borrow_date),
    CONSTRAINT chk_borrow_renew CHECK (renew_count >= 0),
    CONSTRAINT chk_borrow_status CHECK (status IN ('借出', '已还')),
    CONSTRAINT chk_borrow_closed CHECK ((status = '借出' AND return_date IS NULL) OR (status = '已还' AND return_date IS NOT NULL)),
    CONSTRAINT fk_borrow_reader FOREIGN KEY (reader_id) REFERENCES reader (reader_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_borrow_copy FOREIGN KEY (barcode) REFERENCES book_copy (barcode) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_borrow_librarian FOREIGN KEY (librarian_id) REFERENCES librarian (librarian_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='借阅记录表';

-- ------------------------------------------------------------
-- 8. 预约记录 reservation（DS07，读者×书目 M:N 联系实体化；1:N 外键实现）
--    同一 ISBN 内排队序号唯一且递增；提交后待审核，3 个月未审核通过自动失败，
--    审核通过后 3 天内须到馆借书，逾期自动失效
-- ------------------------------------------------------------
CREATE TABLE reservation (
    resv_id         INT         NOT NULL AUTO_INCREMENT COMMENT '预约编号 PK',
    reader_id       INT         NOT NULL                COMMENT '预约人 FK → reader.reader_id',
    isbn            VARCHAR(20) NOT NULL                COMMENT '预约书目 FK → book.isbn（挂书目不挂副本）',
    resv_date       DATETIME    NOT NULL                COMMENT '预约提交时间',
    queue_no        INT         NOT NULL                COMMENT '同 ISBN 内排队序号',
    available_date  DATETIME    NULL                    COMMENT '馆员审核通过时间（3 天借书期限起点）',
    status          VARCHAR(10) NOT NULL DEFAULT '待审核' COMMENT '待审核/已通过/已拒绝/已完成/已失效/已失败/已取消',
    PRIMARY KEY (resv_id),
    CONSTRAINT uk_reservation_isbn_queue UNIQUE (isbn, queue_no),
    CONSTRAINT chk_resv_queue CHECK (queue_no > 0),
    CONSTRAINT chk_resv_status CHECK (status IN ('待审核', '已通过', '已拒绝', '已完成', '已失效', '已失败', '已取消')),
    CONSTRAINT fk_resv_reader FOREIGN KEY (reader_id) REFERENCES reader (reader_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_resv_book FOREIGN KEY (isbn) REFERENCES book (isbn) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='预约记录表';

-- ------------------------------------------------------------
-- 9. 罚款记录 fine（DS08，弱实体：borrow_id 外键 + 唯一 → 1:1 依附借阅）
-- ------------------------------------------------------------
CREATE TABLE fine (
    fine_id       INT          NOT NULL AUTO_INCREMENT COMMENT '罚款编号 PK',
    borrow_id     INT          NOT NULL                COMMENT '依附借阅 FK → borrow_record.borrow_id（1:1）',
    amount        DECIMAL(6,2) NOT NULL                COMMENT '罚款金额 = 逾期天数 × 0.10 元（R04）',
    fine_date     DATETIME     NOT NULL                COMMENT '罚款产生时间',
    pay_date      DATETIME     NULL                    COMMENT '缴纳时间；NULL 表示未缴',
    status        VARCHAR(10)  NOT NULL DEFAULT '未缴'  COMMENT '缴纳状态：未缴/已缴',
    librarian_id  VARCHAR(20)  NULL                    COMMENT '登记缴费馆员 FK → librarian.librarian_id',
    PRIMARY KEY (fine_id),
    CONSTRAINT uk_fine_borrow UNIQUE (borrow_id),
    CONSTRAINT chk_fine_amount CHECK (amount >= 0),
    CONSTRAINT chk_fine_status CHECK (status IN ('未缴', '已缴')),
    CONSTRAINT chk_fine_payment CHECK ((status = '未缴' AND pay_date IS NULL) OR (status = '已缴' AND pay_date IS NOT NULL)),
    CONSTRAINT fk_fine_borrow FOREIGN KEY (borrow_id) REFERENCES borrow_record (borrow_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_fine_librarian FOREIGN KEY (librarian_id) REFERENCES librarian (librarian_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='罚款记录表';

-- ------------------------------------------------------------
-- 索引设计（命名遵循 A《命名规范》：pk_/uk_/idx_）
-- 高频查询：ISBN、书名、学号、借阅人、应还日期（逾期）、状态
-- 外键索引在上述 CREATE TABLE 中以 KEY 形式补齐，此处创建纯查询索引
-- ------------------------------------------------------------
CREATE INDEX idx_book_title            ON book (title);
CREATE INDEX idx_book_author           ON book (author);
CREATE INDEX idx_book_category_id      ON book (category_id);
CREATE INDEX idx_reader_type_id        ON reader (type_id);
CREATE INDEX idx_reader_status         ON reader (status);
CREATE INDEX idx_book_copy_isbn        ON book_copy (isbn);
CREATE INDEX idx_book_copy_status      ON book_copy (status);
CREATE INDEX idx_borrow_record_reader_id ON borrow_record (reader_id);
CREATE INDEX idx_borrow_record_barcode ON borrow_record (barcode);
CREATE INDEX idx_borrow_record_due_date ON borrow_record (due_date);
CREATE INDEX idx_borrow_record_status  ON borrow_record (status);
CREATE INDEX idx_borrow_record_reader_status ON borrow_record (reader_id, status);
CREATE INDEX idx_borrow_record_librarian_id ON borrow_record (librarian_id);
CREATE INDEX idx_reservation_reader_id ON reservation (reader_id);
CREATE INDEX idx_reservation_isbn_status ON reservation (isbn, status);
CREATE INDEX idx_fine_status           ON fine (status);
CREATE INDEX idx_fine_librarian_id     ON fine (librarian_id);

-- ============================================================
-- 十、融入课程实验知识的建库自检（实验 1.1 / 2.1 / 2.2 / 2.3）
-- 说明：以下语句均为只读或自清理演示，可随 schema.sql 反复执行，
--       不改动 9 张冻结业务表；每条标注对应的课程实验知识点。
-- ============================================================

-- 实验1.1 MySQL 信息显示：SHOW / DESCRIBE 验证库、表、索引
SHOW DATABASES;
SHOW TABLES;
SHOW CREATE TABLE book;
DESC borrow_record;
SHOW INDEX FROM borrow_record;

-- 实验1.1 表的复制与修改（临时表，执行后删除）：LIKE / ALTER / RENAME / DROP
DROP TABLE IF EXISTS tmp_ddl_demo;
DROP TABLE IF EXISTS tmp_ddl_demo2;
CREATE TABLE IF NOT EXISTS tmp_ddl_demo LIKE reader;             -- CREATE TABLE ... LIKE
ALTER TABLE tmp_ddl_demo ADD COLUMN demo_memo VARCHAR(30) NULL;  -- ALTER TABLE ADD COLUMN
ALTER TABLE tmp_ddl_demo DROP COLUMN demo_memo;                  -- ALTER TABLE DROP COLUMN
RENAME TABLE tmp_ddl_demo TO tmp_ddl_demo2;                      -- RENAME TABLE
DROP TABLE IF EXISTS tmp_ddl_demo2;                              -- DROP TABLE IF EXISTS

-- 实验2.1 唯一索引 / 复合索引 / HASH 索引（临时表，执行后删除）
DROP TABLE IF EXISTS tmp_idx_demo;
CREATE TABLE IF NOT EXISTS tmp_idx_demo (
    code VARCHAR(10) NOT NULL,
    name VARCHAR(20) NOT NULL,
    memo VARCHAR(20),
    PRIMARY KEY (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE UNIQUE INDEX uk_tmp_idx_demo_name ON tmp_idx_demo (name);       -- 唯一索引
CREATE INDEX idx_tmp_idx_demo_name_memo ON tmp_idx_demo (name, memo);  -- 复合索引
SHOW INDEX FROM tmp_idx_demo;
DROP INDEX idx_tmp_idx_demo_name_memo ON tmp_idx_demo;                 -- DROP INDEX
DROP TABLE IF EXISTS tmp_idx_demo;

-- MEMORY 引擎上的 HASH 索引（实验2.1 要求的 HASH 索引类型）
DROP TABLE IF EXISTS tmp_hash_demo;
CREATE TABLE IF NOT EXISTS tmp_hash_demo (
    code VARCHAR(10) NOT NULL,
    name VARCHAR(20),
    INDEX idx_tmp_hash_code USING HASH (code)
) ENGINE=MEMORY DEFAULT CHARSET=utf8mb4;
SHOW INDEX FROM tmp_hash_demo;
DROP TABLE IF EXISTS tmp_hash_demo;

-- 实验2.2 / 2.3 完整性负向测试（取消注释执行，预期均报错，证明约束生效）
-- INSERT INTO reader_type(type_name,max_books,loan_days,max_renew) VALUES('本科生',5,30,1);  -- ERROR 1062 UNIQUE
-- INSERT INTO book(isbn,title,category_id) VALUES('TEMP001','无分类','NO_SUCH');             -- ERROR 1452 FK
-- UPDATE reader_type SET max_books = 0 WHERE type_id = 1;                                    -- ERROR 3819 CHECK
-- INSERT INTO fine(borrow_id,amount,fine_date) VALUES(6,1.00,NOW());                          -- ERROR 1062 1:1 UNIQUE
-- UPDATE fine SET status='已缴' WHERE fine_id=3;                                              -- ERROR 3819 CHECK pay_date

-- ------------------------------------------------------------
-- 表结构冻结声明：本脚本与 sample_data.sql 交付后，表名字段名不再变更；
-- C 阶段 advanced.sql（视图/触发器/存储过程/函数）与 D 阶段应用代码按此为准。
-- ------------------------------------------------------------
