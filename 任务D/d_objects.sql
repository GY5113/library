-- 校园图书借阅管理系统 · D 端登录账号补建脚本
-- 说明：业务表由 B 的 schema.sql 冻结；视图、函数、存储过程、触发器、事件由 C 的 advanced.sql 提供。
-- 本文件补 D 自己需要的登录账号表 sys_user、站内消息表 message / message_recipient
-- 以及续借申请表 renew_request；同名表已存在时不会重复创建。
-- 每个对象前面的 -- @object 标记由 db.py 解析，不要删。

-- @object TABLE:sys_user
CREATE TABLE IF NOT EXISTS sys_user (
    user_id       INT          NOT NULL AUTO_INCREMENT COMMENT '账号编号 PK',
    account       VARCHAR(20)  NOT NULL                COMMENT '登录账号：馆员工号或读者学号',
    password_hash CHAR(64)     NOT NULL                COMMENT 'SHA-256 密码摘要，演示密码统一为 123456',
    role          VARCHAR(10)  NOT NULL                COMMENT '角色：读者/馆员/系统管理员',
    ref_id        VARCHAR(20)  NOT NULL                COMMENT '关联读者编号或馆员工号',
    display_name  VARCHAR(50)  NOT NULL                COMMENT '页面显示的姓名',
    status        VARCHAR(10)  NOT NULL DEFAULT '正常'  COMMENT '账号状态：正常/停用',
    PRIMARY KEY (user_id),
    CONSTRAINT uk_sys_user_account UNIQUE (account),
    CONSTRAINT chk_sys_user_role CHECK (role IN ('读者', '馆员', '系统管理员')),
    CONSTRAINT chk_sys_user_status CHECK (status IN ('正常', '停用'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='登录账号表';

INSERT IGNORE INTO sys_user (account, password_hash, role, ref_id, display_name) VALUES
    ('admin',       '8d969eef6ecad3c29a3a629280e686cf0c3f5d5a86aff3ca12020c923adc6c92', '系统管理员', 'L001', '张馆长'),
    ('lib001',      '8d969eef6ecad3c29a3a629280e686cf0c3f5d5a86aff3ca12020c923adc6c92', '馆员',     'L002', '李馆员'),
    ('2026010101',  '8d969eef6ecad3c29a3a629280e686cf0c3f5d5a86aff3ca12020c923adc6c92', '读者',     '1',    '张伟'),
    ('2026010102',  '8d969eef6ecad3c29a3a629280e686cf0c3f5d5a86aff3ca12020c923adc6c92', '读者',     '2',    '李娜');

-- @object TABLE:message
CREATE TABLE IF NOT EXISTS message (
    message_id      INT          NOT NULL AUTO_INCREMENT COMMENT '消息编号 PK',
    sender_user_id  INT          NOT NULL                COMMENT '发件人 sys_user.user_id',
    sender_name     VARCHAR(50)  NOT NULL                COMMENT '发件人姓名快照',
    sender_role     VARCHAR(10)  NOT NULL                COMMENT '发件人角色：读者/馆员/系统管理员',
    subject         VARCHAR(100) NOT NULL                COMMENT '消息主题',
    content         TEXT         NOT NULL                COMMENT '消息正文',
    sent_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '发送时间',
    PRIMARY KEY (message_id),
    KEY idx_message_sender (sender_user_id, sent_at),
    CONSTRAINT chk_message_sender_role CHECK (sender_role IN ('读者', '馆员', '系统管理员'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='站内消息表';

-- @object TABLE:message_recipient
CREATE TABLE IF NOT EXISTS message_recipient (
    message_id        INT      NOT NULL COMMENT '消息编号 FK → message.message_id',
    recipient_user_id INT      NOT NULL COMMENT '收件人 sys_user.user_id',
    read_at           DATETIME NULL     COMMENT '收件人阅读时间，NULL 表示未读',
    PRIMARY KEY (message_id, recipient_user_id),
    KEY idx_message_recipient_user (recipient_user_id, read_at),
    CONSTRAINT fk_message_recipient_message FOREIGN KEY (message_id)
        REFERENCES message (message_id) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='站内消息收件人表';

-- @object TABLE:renew_request
CREATE TABLE IF NOT EXISTS renew_request (
    request_id   INT          NOT NULL AUTO_INCREMENT COMMENT '续借申请编号 PK',
    borrow_id    INT          NOT NULL                COMMENT '借阅记录编号 FK → borrow_record.borrow_id',
    reader_id    INT          NOT NULL                COMMENT '申请读者编号 FK → reader.reader_id',
    isbn         VARCHAR(20)  NOT NULL                COMMENT '书目 ISBN，用于限制每位读者每本书只能申请一次',
    apply_time   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '申请提交时间',
    status       VARCHAR(10)  NOT NULL DEFAULT '待审核' COMMENT '状态：待审核/处理中/已同意/已拒绝',
    reviewer_id  VARCHAR(20)  NULL                    COMMENT '审核馆员工号 FK → librarian.librarian_id',
    review_time  DATETIME     NULL                    COMMENT '审核时间',
    review_note  VARCHAR(255) NULL                    COMMENT '审核说明或系统自动续借结果',
    PRIMARY KEY (request_id),
    KEY idx_renew_request_reader_isbn (reader_id, isbn, status),
    KEY idx_renew_request_status (status, apply_time),
    KEY idx_renew_request_borrow (borrow_id),
    CONSTRAINT chk_renew_request_status CHECK (status IN ('待审核', '处理中', '已同意', '已拒绝')),
    CONSTRAINT fk_renew_request_borrow FOREIGN KEY (borrow_id)
        REFERENCES borrow_record (borrow_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_renew_request_reader FOREIGN KEY (reader_id)
        REFERENCES reader (reader_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_renew_request_book FOREIGN KEY (isbn)
        REFERENCES book (isbn) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_renew_request_librarian FOREIGN KEY (reviewer_id)
        REFERENCES librarian (librarian_id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='续借申请表';
