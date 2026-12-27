"""数据库连接与对象探测。

业务读写统一从这里拿连接；d_objects.sql 补 D 的登录账号表 sys_user 和站内消息表
message / message_recipient，C 的 advanced.sql 提供视图、函数、存储过程和触发器，本文件不会改写它们。
"""

import re
from pathlib import Path
from time import sleep

import pymysql
from flask import has_request_context, session
from pymysql.constants import CLIENT, ER
from pymysql.cursors import Cursor, DictCursor

from config import DB_CONFIG


def get_connection():
    conn = pymysql.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        database=DB_CONFIG["database"],
        charset="utf8mb4",
        cursorclass=DictCursor,
        client_flag=CLIENT.MULTI_STATEMENTS,
        autocommit=False,
    )
    # 按登录角色设置会话隔离级别；读者和馆员使用读已提交，借还后其他读者刷新即可看到同步结果。
    user = session.get("user") if has_request_context() else None
    if user:
        level = "REPEATABLE READ" if user["role"] == "系统管理员" else "READ COMMITTED"
        try:
            with conn.cursor() as cur:
                cur.execute(f"SET SESSION TRANSACTION ISOLATION LEVEL {level}")
        except Exception:
            conn.close()
            raise
    return conn


def query(sql, args=None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.fetchall()
    finally:
        conn.close()


def execute(sql, args=None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            affected = cur.execute(sql, args or ())
        conn.commit()
        return affected
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def call_procedure(proc_name, params):
    """调用存储过程并返回 OUT 参数；params 中为 None 的位置视为 OUT。"""
    conn = get_connection()
    try:
        with conn.cursor(Cursor) as cur:
            max_attempts = 3
            for attempt in range(1, max_attempts + 1):
                try:
                    cur.callproc(proc_name, params)
                    break
                except pymysql.err.OperationalError as exc:
                    if exc.args[0] != ER.LOCK_DEADLOCK or attempt == max_attempts:
                        raise
                    conn.rollback()
                    sleep(0.05 * attempt)
            outputs = []
            for index, value in enumerate(params):
                if value is None:
                    cur.execute(f"SELECT @_{proc_name}_{index}")
                    row = cur.fetchone()
                    outputs.append(row[0] if row else None)
        conn.commit()
        return outputs
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def object_exists(obj_type, name):
    schema = DB_CONFIG["database"]
    if obj_type.upper() == "VIEW":
        sql = ("SELECT COUNT(*) AS n FROM information_schema.VIEWS "
               "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s")
    elif obj_type.upper() in ("PROCEDURE", "FUNCTION"):
        sql = ("SELECT COUNT(*) AS n FROM information_schema.ROUTINES "
               "WHERE ROUTINE_SCHEMA = %s AND ROUTINE_NAME = %s "
               "AND ROUTINE_TYPE = %s")
        row = query(sql, (schema, name, obj_type.upper()))
        return row[0]["n"] > 0
    elif obj_type.upper() == "TRIGGER":
        sql = ("SELECT COUNT(*) AS n FROM information_schema.TRIGGERS "
               "WHERE TRIGGER_SCHEMA = %s AND TRIGGER_NAME = %s")
    elif obj_type.upper() == "TABLE":
        sql = ("SELECT COUNT(*) AS n FROM information_schema.TABLES "
               "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s")
        row = query(sql, (schema, name))
        return row[0]["n"] > 0
    else:
        return False
    row = query(sql, (schema, name))
    return row[0]["n"] > 0


def migrate_if_needed():
    """升级已有数据库：补充预约取消状态，并允许续借未成功后重新申请。"""
    schema = DB_CONFIG["database"]
    create_rows = query("SHOW CREATE TABLE reservation")
    create_sql = " ".join(str(value) for value in create_rows[0].values()) if create_rows else ""
    if "已取消" not in create_sql:
        execute(
            """ALTER TABLE reservation DROP CHECK chk_resv_status,
               ADD CONSTRAINT chk_resv_status
                   CHECK (status IN ('待审核', '已通过', '已拒绝', '已完成', '已失效', '已失败', '已取消'))"""
        )
    unique_key = query(
        """SELECT 1 AS ok FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'renew_request'
              AND INDEX_NAME = 'uk_renew_request_reader_isbn' LIMIT 1""",
        (schema,),
    )
    if unique_key:
        execute(
            """ALTER TABLE renew_request
               DROP INDEX uk_renew_request_reader_isbn,
               ADD INDEX idx_renew_request_reader_isbn (reader_id, isbn, status)"""
        )


def bootstrap_if_needed():
    """读取 d_objects.sql，按 @object 标记逐个补建缺失对象，并执行必要的数据结构升级。"""
    sql_file = Path(__file__).with_name("d_objects.sql")
    text = sql_file.read_text(encoding="utf-8")
    chunks = re.split(r"(?m)^-- @object\s+(\w+):(\w+)\s*$", text)
    created, skipped = [], []

    conn = get_connection()
    try:
        with conn.cursor(Cursor) as cur:
            for index in range(1, len(chunks), 3):
                obj_type, name, body = chunks[index], chunks[index + 1], chunks[index + 2]
                if object_exists(obj_type, name):
                    skipped.append(name)
                    continue
                cur.execute(body.strip())
                conn.commit()
                created.append(name)
    finally:
        conn.close()
    migrate_if_needed()
    return created, skipped
