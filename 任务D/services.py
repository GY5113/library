"""D 端业务服务：基础数据 CRUD 与高级 SQL 对象调用。

借书、还书、续借、预约只负责把参数送给 C 的存储过程；
逾期清单、借阅统计只查 C 的视图。这里不重复写业务规则。
"""

import hashlib
from decimal import Decimal

import db  # pyright: ignore[reportImplicitRelativeImport]
from config import DEFAULT_LIBRARIAN_ID  # pyright: ignore[reportImplicitRelativeImport]


def _like(value):
    """构造模糊匹配参数：转义 %, _ 和反斜杠，避免用户输入被当成通配符。"""
    if not value:
        return None
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


DEFAULT_PASSWORD_HASH = hashlib.sha256(b"123456").hexdigest()


def sync_registered_accounts():
    """为所有在册读者和馆员补齐并同步登录账号，默认密码 123456，返回新建账号数。"""
    users = db.query(
        """SELECT user_id, account, role, ref_id, display_name, status
             FROM sys_user ORDER BY user_id"""
    )
    accounts = {row["account"].lower(): row for row in users}
    reader_accounts, staff_accounts = {}, {}
    for row in users:
        if row["role"] == "读者":
            try:
                reader_accounts[int(row["ref_id"])] = row
            except (TypeError, ValueError):
                continue
        else:
            staff_accounts[row["ref_id"]] = row

    created = 0
    for reader in db.query(
        "SELECT reader_id, reader_no, name, status FROM reader ORDER BY reader_id"
    ):
        target_status = "停用" if reader["status"] == "注销" else "正常"
        existing = reader_accounts.get(int(reader["reader_id"]))
        if existing:
            new_account = reader["reader_no"]
            old_account = existing["account"]
            if old_account.lower() != new_account.lower() and new_account.lower() not in accounts:
                db.execute("UPDATE sys_user SET account = %s WHERE user_id = %s",
                           (new_account, existing["user_id"]))
                accounts.pop(old_account.lower(), None)
                accounts[new_account.lower()] = existing
            if existing["display_name"] != reader["name"] or existing["status"] != target_status:
                db.execute(
                    "UPDATE sys_user SET display_name = %s, status = %s WHERE user_id = %s",
                    (reader["name"], target_status, existing["user_id"]),
                )
            continue
        if reader["reader_no"].lower() in accounts:
            continue
        db.execute(
            """INSERT INTO sys_user (account, password_hash, role, ref_id, display_name, status)
               VALUES (%s, %s, '读者', %s, %s, %s)""",
            (reader["reader_no"], DEFAULT_PASSWORD_HASH, str(reader["reader_id"]),
             reader["name"], target_status),
        )
        accounts[reader["reader_no"].lower()] = {"account": reader["reader_no"]}
        created += 1

    for librarian in db.query(
        "SELECT librarian_id, name, role FROM librarian ORDER BY librarian_id"
    ):
        existing = staff_accounts.get(librarian["librarian_id"])
        if existing:
            if existing["display_name"] != librarian["name"] or existing["role"] != librarian["role"]:
                db.execute(
                    "UPDATE sys_user SET display_name = %s, role = %s WHERE user_id = %s",
                    (librarian["name"], librarian["role"], existing["user_id"]),
                )
            continue
        preferred = librarian["librarian_id"].lower()
        if preferred in accounts:
            continue
        db.execute(
            """INSERT INTO sys_user (account, password_hash, role, ref_id, display_name, status)
               VALUES (%s, %s, %s, %s, %s, '正常')""",
            (preferred, DEFAULT_PASSWORD_HASH, librarian["role"],
             librarian["librarian_id"], librarian["name"]),
        )
        accounts[preferred] = {"account": preferred}
        created += 1
    return created


def authenticate(account, password):
    """按账号和密码摘要查登录用户，读者同时带出学号用于数据隔离。"""
    digest = hashlib.sha256((password or "").encode("utf-8")).hexdigest()
    rows = db.query(
        """SELECT u.user_id, u.account, u.role, u.ref_id, u.display_name,
                  r.reader_id, r.reader_no
             FROM sys_user u
             LEFT JOIN reader r
               ON u.role = '读者' AND r.reader_id = CAST(u.ref_id AS UNSIGNED)
            WHERE u.account = %s AND u.password_hash = %s AND u.status = '正常'""",
        (account, digest),
    )
    if not rows:
        return None
    user = rows[0]
    if user["role"] == "读者" and user["reader_no"] is None:
        return None
    return user


def borrow_belongs_to_reader(borrow_id, reader_id):
    rows = db.query(
        "SELECT 1 AS ok FROM borrow_record WHERE borrow_id = %s AND reader_id = %s",
        (borrow_id, reader_id),
    )
    return bool(rows)


def dashboard_counts():
    sql = """
        SELECT
            (SELECT COUNT(*) FROM reader WHERE status <> '注销') AS reader_count,
            (SELECT COUNT(*) FROM book) AS book_count,
            (SELECT COUNT(*) FROM book_copy) AS copy_count,
            (SELECT COUNT(*) FROM borrow_record WHERE status = '借出') AS active_borrows,
            (SELECT COUNT(*) FROM v_overdue_borrow) AS overdue_count,
            (SELECT COALESCE(SUM(accrued_fine), 0) FROM v_overdue_borrow) AS overdue_accrual_total,
            (SELECT COALESCE(SUM(amount), 0) FROM fine WHERE status = '未缴') AS generated_unpaid_total
    """
    counts = db.query(sql)[0]
    counts["debt_readers"] = len(owed_by_reader())
    return counts


# ---------------- 读者 ----------------

def list_reader_types():
    return db.query("SELECT * FROM reader_type ORDER BY type_id")


def list_readers(keyword="", status=""):
    clauses, args = [], []
    if keyword:
        clauses.append("(r.reader_no LIKE %s OR r.name LIKE %s)")
        args.extend([_like(keyword), _like(keyword)])
    if status:
        clauses.append("r.status = %s")
        args.append(status)
    sql = """
        SELECT r.reader_id, r.reader_no, r.name, r.gender, r.phone, r.reg_date,
               r.status, r.type_id, rt.type_name, rt.max_books, rt.loan_days,
               rt.max_renew,
               (SELECT COUNT(*) FROM borrow_record br
                 WHERE br.reader_id = r.reader_id AND br.status = '借出') AS borrowed_count
          FROM reader r
          JOIN reader_type rt ON rt.type_id = r.type_id
    """
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY r.reader_id"
    return db.query(sql, args)


def get_reader(reader_id):
    rows = db.query("SELECT * FROM reader WHERE reader_id = %s", (reader_id,))
    return rows[0] if rows else None


def create_reader(data):
    sql = """
        INSERT INTO reader (reader_no, name, gender, phone, reg_date, status, type_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """
    args = (
        data["reader_no"].strip(),
        data["name"].strip(),
        data.get("gender") or None,
        (data.get("phone") or "").strip() or None,
        data.get("reg_date") or None,
        "正常",
        int(data["type_id"]),
    )
    db.execute(sql, args)
    sync_registered_accounts()


def update_reader(reader_id, data):
    sql = """
        UPDATE reader
           SET reader_no = %s, name = %s, gender = %s, phone = %s,
               reg_date = %s, status = %s, type_id = %s
         WHERE reader_id = %s
    """
    args = (
        data["reader_no"].strip(),
        data["name"].strip(),
        data.get("gender") or None,
        (data.get("phone") or "").strip() or None,
        data.get("reg_date") or None,
        data.get("status") or "正常",
        int(data["type_id"]),
        reader_id,
    )
    db.execute(sql, args)
    sync_registered_accounts()


def delete_reader(reader_id):
    active = db.query(
        "SELECT COUNT(*) AS n FROM borrow_record WHERE reader_id = %s AND status = '借出'",
        (reader_id,),
    )[0]["n"]
    if active:
        return False, "该读者还有在借图书，不能删除"
    unpaid = db.query(
        """SELECT COUNT(*) AS n FROM fine f
             JOIN borrow_record br ON br.borrow_id = f.borrow_id
            WHERE br.reader_id = %s AND f.status = '未缴'""",
        (reader_id,),
    )[0]["n"]
    if unpaid:
        return False, "该读者还有未缴罚款，不能删除"
    history = db.query(
        """SELECT (SELECT COUNT(*) FROM borrow_record WHERE reader_id = %s) AS borrows,
                  (SELECT COUNT(*) FROM reservation WHERE reader_id = %s) AS reservations""",
        (reader_id, reader_id),
    )[0]
    if history["borrows"] or history["reservations"]:
        return False, "该读者存在历史借阅或预约记录，不能删除"
    db.execute("DELETE FROM reader WHERE reader_id = %s", (reader_id,))
    db.execute("DELETE FROM sys_user WHERE role = '读者' AND ref_id = %s", (str(reader_id),))
    return True, "读者记录已删除"


# ---------------- 图书、副本、分类 ----------------

def list_books(q="", isbn="", title="", author="", category_id=""):
    clauses, args = [], []
    if q:
        clauses.append("(b.isbn LIKE %s OR b.title LIKE %s OR b.author LIKE %s)")
        args.extend([_like(q), _like(q), _like(q)])
    if isbn:
        clauses.append("b.isbn LIKE %s")
        args.append(_like(isbn))
    if title:
        clauses.append("b.title LIKE %s")
        args.append(_like(title))
    if author:
        clauses.append("b.author LIKE %s")
        args.append(_like(author))
    if category_id:
        clauses.append("b.category_id = %s")
        args.append(category_id)
    sql = """
        SELECT b.isbn, b.title, b.author, b.publisher, b.publish_year, b.price,
               b.category_id, c.category_name,
               (SELECT COUNT(*) FROM book_copy bc WHERE bc.isbn = b.isbn) AS copy_count,
               (SELECT COUNT(*) FROM book_copy bc
                 WHERE bc.isbn = b.isbn AND bc.status = '在馆') AS available_count
          FROM book b
          LEFT JOIN category c ON c.category_id = b.category_id
    """
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY b.isbn"
    return db.query(sql, args)


def get_book(isbn):
    rows = db.query("SELECT * FROM book WHERE isbn = %s", (isbn,))
    return rows[0] if rows else None


def create_book(data):
    sql = """
        INSERT INTO book (isbn, title, author, publisher, publish_year, price, category_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """
    args = (
        data["isbn"].strip(),
        data["title"].strip(),
        (data.get("author") or "").strip() or None,
        (data.get("publisher") or "").strip() or None,
        int(data["publish_year"]) if data.get("publish_year") else None,
        Decimal(data["price"]) if data.get("price") else None,
        data["category_id"],
    )
    db.execute(sql, args)


def update_book(isbn, data):
    sql = """
        UPDATE book
           SET title = %s, author = %s, publisher = %s, publish_year = %s,
               price = %s, category_id = %s
         WHERE isbn = %s
    """
    args = (
        data["title"].strip(),
        (data.get("author") or "").strip() or None,
        (data.get("publisher") or "").strip() or None,
        int(data["publish_year"]) if data.get("publish_year") else None,
        Decimal(data["price"]) if data.get("price") else None,
        data["category_id"],
        isbn,
    )
    db.execute(sql, args)


def delete_book(isbn):
    active = db.query(
        """SELECT COUNT(*) AS n
             FROM borrow_record br
             JOIN book_copy bc ON bc.barcode = br.barcode
            WHERE bc.isbn = %s AND br.status = '借出'""",
        (isbn,),
    )[0]["n"]
    if active:
        return False, "该书目存在尚未归还的借阅记录，不能删除"
    copies = db.query("SELECT COUNT(*) AS n FROM book_copy WHERE isbn = %s", (isbn,))[0]["n"]
    if copies:
        return False, "该书还有馆藏副本，请先删除副本"
    reservations = db.query("SELECT COUNT(*) AS n FROM reservation WHERE isbn = %s", (isbn,))[0]["n"]
    if reservations:
        return False, "该书目还有预约记录，不能删除"
    renew_requests = db.query("SELECT COUNT(*) AS n FROM renew_request WHERE isbn = %s", (isbn,))[0]["n"]
    if renew_requests:
        return False, "该书目还有续借申请记录，不能删除"
    db.execute("DELETE FROM book WHERE isbn = %s", (isbn,))
    return True, "书目已删除"


def list_copies(isbn="", q=""):
    sql = """
        SELECT bc.barcode, bc.isbn, bc.in_date, bc.status, b.title
          FROM book_copy bc
          JOIN book b ON b.isbn = bc.isbn
    """
    clauses, args = [], []
    if isbn:
        clauses.append("bc.isbn = %s")
        args.append(isbn)
    if q:
        clauses.append("(bc.barcode LIKE %s OR bc.isbn LIKE %s OR b.title LIKE %s)")
        args.extend([_like(q), _like(q), _like(q)])
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY bc.barcode"
    return db.query(sql, args)


def create_copy(data):
    sql = "INSERT INTO book_copy (barcode, isbn, in_date, status) VALUES (%s, %s, %s, %s)"
    db.execute(sql, (
        data["barcode"].strip(),
        data["isbn"].strip(),
        data.get("in_date") or None,
        data.get("status") or "在馆",
    ))


def update_copy_status(barcode, status):
    db.execute("UPDATE book_copy SET status = %s WHERE barcode = %s", (status, barcode))


def delete_copy(barcode):
    copy_rows = db.query("SELECT status FROM book_copy WHERE barcode = %s", (barcode,))
    if not copy_rows:
        return False, "副本不存在"
    active = db.query(
        "SELECT COUNT(*) AS n FROM borrow_record WHERE barcode = %s AND status = '借出'",
        (barcode,),
    )[0]["n"]
    if active or copy_rows[0]["status"] == "借出":
        return False, "该副本正在借出，不能删除"
    if copy_rows[0]["status"] == "预约保留":
        return False, "该副本已为预约读者保留，不能删除"
    history = db.query(
        "SELECT COUNT(*) AS n FROM borrow_record WHERE barcode = %s", (barcode,)
    )[0]["n"]
    if history:
        return False, "该副本存在借阅记录，不能删除"
    db.execute("DELETE FROM book_copy WHERE barcode = %s", (barcode,))
    return True, "副本已删除"


def list_categories():
    return db.query("""
        SELECT c.category_id, c.category_name,
               (SELECT COUNT(*) FROM book b WHERE b.category_id = c.category_id) AS book_count
          FROM category c ORDER BY c.category_id
    """)


def create_category(data):
    db.execute(
        "INSERT INTO category (category_id, category_name) VALUES (%s, %s)",
        (data["category_id"].strip(), data["category_name"].strip()),
    )


def update_category(category_id, data):
    db.execute(
        "UPDATE category SET category_name = %s WHERE category_id = %s",
        (data["category_name"].strip(), category_id),
    )


def delete_category(category_id):
    books = db.query("SELECT COUNT(*) AS n FROM book WHERE category_id = %s", (category_id,))[0]["n"]
    if books:
        return False, "该分类下还有书目，不能删除，请先处理这些书目"
    db.execute("DELETE FROM category WHERE category_id = %s", (category_id,))
    return True, "分类已删除"


# ---------------- 调用 C 的存储过程和视图 ----------------

def _proc_message(result_code, message):
    """统一把 C 的结果码和说明整理成页面用的文案：成功/失败 前缀。"""
    prefix = "成功：" if result_code == "OK" else "失败："
    return prefix + (message or "未知异常")


def borrow(reader_no, barcode):
    """调用 C 的 sp_borrow：3 个 IN + 3 个 OUT（借阅号 / 结果码 / 说明）。"""
    outputs = db.call_procedure(
        "sp_borrow",
        [reader_no, barcode, DEFAULT_LIBRARIAN_ID, None, None, None],
    )
    return _proc_message(outputs[1], outputs[2])


def return_book(barcode):
    """调用 C 的 sp_return：OUT 依次为借阅号 / 罚款金额 / 结果码 / 说明。"""
    outputs = db.call_procedure(
        "sp_return",
        [barcode, None, None, None, None],
    )
    return _proc_message(outputs[2], outputs[3]), outputs[1]


def renew(borrow_id, reader_no=None):
    """sp_renew 需要读者证号做归属校验，馆员续借时按借阅记录反查。"""
    if reader_no is None:
        rows = db.query(
            """SELECT r.reader_no
                 FROM borrow_record br
                 JOIN reader r ON r.reader_id = br.reader_id
                WHERE br.borrow_id = %s""",
            (int(borrow_id),),
        )
        reader_no = rows[0]["reader_no"] if rows else ""
    outputs = db.call_procedure(
        "sp_renew",
        [reader_no, int(borrow_id), None, None, None],
    )
    return _proc_message(outputs[1], outputs[2])


def reserve(reader_no, isbn):
    """调用 C 的 sp_reserve：OUT 依次为预约号 / 队号 / 结果码 / 说明。"""
    outputs = db.call_procedure(
        "sp_reserve",
        [reader_no, isbn, None, None, None, None],
    )
    return _proc_message(outputs[2], outputs[3])


# ---------------- 续借申请：读者只能申请，馆员同意后系统自动续借 ----------------

def apply_renewal(reader_id, borrow_id):
    """读者提交续借申请：只能申请本人借出的图书；申请未成功前机会保留，成功续借后才算用掉。"""
    try:
        reader_id = int(reader_id)
        borrow_id = int(borrow_id)
    except (TypeError, ValueError):
        return False, "失败：借阅编号或读者身份无效"
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT br.borrow_id, br.reader_id, br.status, bc.isbn
                     FROM borrow_record br
                     JOIN book_copy bc ON bc.barcode = br.barcode
                    WHERE br.borrow_id = %s""",
                (borrow_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return False, "失败：借阅记录不存在"
            if int(row["reader_id"]) != reader_id:
                conn.rollback()
                return False, "失败：只能为本人的借阅申请续借"
            if row["status"] != "借出":
                conn.rollback()
                return False, "失败：该借阅记录已经归还，不能申请续借"
            # 锁读者行串行化同一读者的并发申请，待审核/处理中/已同意时禁止再次申请；
            # 已拒绝的申请说明本次未成功，续借机会仍保留，允许重新申请。
            cur.execute("SELECT reader_id FROM reader WHERE reader_id = %s FOR UPDATE", (reader_id,))
            cur.execute(
                """SELECT status FROM renew_request
                    WHERE reader_id = %s AND isbn = %s
                      AND status IN ('待审核', '处理中', '已同意')
                    ORDER BY request_id DESC LIMIT 1 FOR UPDATE""",
                (reader_id, row["isbn"]),
            )
            existing = cur.fetchone()
            if existing:
                if existing["status"] == "已同意":
                    message = "失败：这本书已成功续借过，续借机会已使用"
                else:
                    message = f"失败：这本书已有{existing['status']}的续借申请，不能重复申请"
                conn.rollback()
                return False, message
            cur.execute(
                """INSERT INTO renew_request (borrow_id, reader_id, isbn)
                   VALUES (%s, %s, %s)""",
                (borrow_id, reader_id, row["isbn"]),
            )
            conn.commit()
            return True, "成功：续借申请已提交，等待馆员审核，同意后系统会自动续借"
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _renew_request_query():
    return """
        SELECT rr.request_id, rr.borrow_id, rr.reader_id, rr.isbn,
               rr.apply_time, rr.status, rr.reviewer_id, rr.review_time, rr.review_note,
               r.reader_no, r.name AS reader_name,
               b.title, bc.barcode, br.due_date, br.renew_count, br.status AS borrow_status
          FROM renew_request rr
          JOIN reader r ON r.reader_id = rr.reader_id
          JOIN borrow_record br ON br.borrow_id = rr.borrow_id
          JOIN book_copy bc ON bc.barcode = br.barcode
          JOIN book b ON b.isbn = rr.isbn
    """


def list_renew_requests(reader_id=None):
    """馆员查看全部续借申请；读者传入 reader_id 时只返回本人的申请。"""
    sql = _renew_request_query()
    args = []
    if reader_id is not None:
        sql += " WHERE rr.reader_id = %s"
        args.append(int(reader_id))
    sql += """
         ORDER BY CASE rr.status WHEN '待审核' THEN 0 WHEN '处理中' THEN 1 ELSE 2 END,
                  rr.apply_time DESC, rr.request_id DESC
    """
    return db.query(sql, args)


def get_renew_request(request_id):
    rows = db.query(_renew_request_query() + " WHERE rr.request_id = %s", (int(request_id),))
    return rows[0] if rows else None


def pending_renewal_count():
    rows = db.query("SELECT COUNT(*) AS n FROM renew_request WHERE status = '待审核'")
    return rows[0]["n"] if rows else 0


def approve_renewal(request_id, librarian_id):
    """馆员点击同意：先原子抢占待审核申请，再调用 sp_renew 由系统自动续借。

    多条线程/多个馆员同时点同意时，只有把状态从待审核改为处理中的那一个线程会继续调用续借过程。
    """
    try:
        request_id = int(request_id)
    except (TypeError, ValueError):
        return False, "失败：续借申请编号无效"
    claimed = db.execute(
        """UPDATE renew_request
              SET status = '处理中', reviewer_id = %s, review_time = NOW()
            WHERE request_id = %s AND status = '待审核'""",
        (librarian_id, request_id),
    )
    if not claimed:
        row = get_renew_request(request_id)
        if row is None:
            return False, "失败：续借申请不存在"
        return False, f"失败：该续借申请已处理（当前状态：{row['status']}）"
    row = get_renew_request(request_id)
    try:
        message = renew(row["borrow_id"])
    except Exception:
        db.execute(
            """UPDATE renew_request
                  SET status = '待审核', reviewer_id = NULL, review_time = NULL,
                      review_note = '系统调用续借过程异常，请重试'
                WHERE request_id = %s AND status = '处理中'""",
            (request_id,),
        )
        raise
    ok = str(message).startswith("成功")
    note = str(message) if ok else f"{message}；本次未续借成功，申请机会保留，可重新申请"
    db.execute(
        """UPDATE renew_request
              SET status = %s, review_note = %s
            WHERE request_id = %s AND status = '处理中'""",
        ("已同意" if ok else "已拒绝", note[:255], request_id),
    )
    return ok, message


def reject_renewal(request_id, librarian_id):
    """馆员拒绝待审核的续借申请，重复点击只有第一次生效。"""
    try:
        request_id = int(request_id)
    except (TypeError, ValueError):
        return False, "失败：续借申请编号无效"
    changed = db.execute(
        """UPDATE renew_request
              SET status = '已拒绝', reviewer_id = %s, review_time = NOW(),
                  review_note = '馆员已拒绝该续借申请'
            WHERE request_id = %s AND status = '待审核'""",
        (librarian_id, request_id),
    )
    if changed:
        return True, "成功：已拒绝该续借申请"
    row = get_renew_request(request_id)
    if row is None:
        return False, "失败：续借申请不存在"
    return False, f"失败：该续借申请已处理（当前状态：{row['status']}）"


def overdue_list():
    # C 视图里罚款列名为 accrued_fine，这里别名回模板使用的 fine_amount
    return db.query("""
        SELECT borrow_id, reader_id, reader_no, reader_name, isbn, title, barcode,
               borrow_date, due_date, overdue_days,
               accrued_fine AS fine_amount, librarian_id, last_reminded_at
          FROM v_overdue_borrow
         ORDER BY overdue_days DESC, due_date
    """)


def record_overdue_reminder(borrow_id):
    changed, = db.call_procedure(
        "sp_record_overdue_reminder", [borrow_id, None],
    )
    return changed == 1


def notify_overdue_reader(borrow_id, sender):
    """把逾期催还信息发送到对应读者的站内消息收件箱。"""
    rows = db.query(
        """SELECT borrow_id, reader_id, reader_no, reader_name, title, barcode,
                  due_date, overdue_days, accrued_fine
             FROM v_overdue_borrow
            WHERE borrow_id = %s""",
        (int(borrow_id),),
    )
    if not rows:
        raise ValueError("该借阅记录当前不在逾期清单中")
    row = rows[0]
    accounts = db.query(
        """SELECT user_id FROM sys_user
            WHERE role = '读者' AND ref_id = %s AND status = '正常'""",
        (str(row["reader_id"]),),
    )
    if not accounts:
        raise ValueError("该读者没有可接收消息的站内账号")
    subject = f"【逾期催还】《{row['title']}》"[:100]
    content = (
        f"{row['reader_name']}（{row['reader_no']}）：\n"
        f"您借阅的《{row['title']}》（条码：{row['barcode']}）应于 {row['due_date']} 归还，"
        f"目前已逾期 {row['overdue_days']} 天，估算逾期罚款 {row['accrued_fine']} 元。\n"
        f"请尽快到图书馆归还该图书并办理还书手续，逾期罚款按每天 0.10 元累计。\n"
        f"发送人：{sender['display_name']}（{sender['role']}）"
    )
    send_message(sender, [accounts[0]["user_id"]], subject, content)


def borrow_stat():
    # C 视图给出累计借阅量、当前在借量和可用副本；借阅人数由 borrow_record 现算
    return db.query("""
        SELECT s.isbn, s.title, s.author, s.category_id, s.category_name,
               s.total_borrows AS borrow_count, s.active_borrows, s.available_copies,
               (SELECT COUNT(DISTINCT br.reader_id)
                  FROM borrow_record br
                  JOIN book_copy bc ON bc.barcode = br.barcode
                 WHERE bc.isbn = s.isbn) AS reader_count
          FROM v_borrow_stat s
         ORDER BY s.total_borrows DESC, s.isbn
    """)


def borrow_rank(limit=10):
    return db.query("""
        SELECT isbn, title, category_name, total_borrows AS borrow_count
          FROM v_borrow_stat
         ORDER BY total_borrows DESC, isbn
         LIMIT %s
    """, (int(limit),))


def category_borrow_summary():
    """调 C 的 sp_category_borrow_summary：过程直接返回结果集，没有 OUT 参数。"""
    return db.query("CALL sp_category_borrow_summary()")


def borrow_history(reader_no="", status=""):
    """按读者学号和状态查完整借阅历史，含罚款金额和经办馆员。"""
    clauses, args = [], []
    if reader_no:
        clauses.append("r.reader_no LIKE %s")
        args.append(_like(reader_no))
    if status:
        clauses.append("br.status = %s")
        args.append(status)
    sql = """
        SELECT br.borrow_id, r.reader_no, r.name AS reader_name,
               bc.barcode, b.isbn, b.title,
               br.borrow_date, br.due_date, br.return_date,
               br.renew_count, br.status, br.librarian_id,
               COALESCE(f.amount, 0) AS fine_amount
          FROM borrow_record br
          JOIN reader r     ON r.reader_id = br.reader_id
          JOIN book_copy bc ON bc.barcode = br.barcode
          JOIN book b       ON b.isbn = bc.isbn
          LEFT JOIN fine f  ON f.borrow_id = br.borrow_id
    """
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY br.borrow_date DESC, br.borrow_id DESC"
    return db.query(sql, args)


def owed_by_reader(reader_no="", include_zero=False):
    """欠费读者=有未缴罚款记录或有当前逾期未还的读者，按人合并，已缴清的不算。"""
    sql = """
        SELECT r.reader_id, r.reader_no, r.name AS reader_name,
               COALESCE(g.generated_amount, 0) AS generated_amount,
               COALESCE(o.overdue_amount, 0) AS overdue_amount,
               COALESCE(g.generated_amount, 0) + COALESCE(o.overdue_amount, 0) AS total_due,
               COALESCE(g.fine_count, 0) AS fine_count,
               COALESCE(o.overdue_count, 0) AS overdue_count
          FROM reader r
          LEFT JOIN (
              SELECT br.reader_id, SUM(f.amount) AS generated_amount, COUNT(*) AS fine_count
                FROM fine f
                JOIN borrow_record br ON br.borrow_id = f.borrow_id
               WHERE f.status = '未缴'
               GROUP BY br.reader_id
          ) g ON g.reader_id = r.reader_id
          LEFT JOIN (
              SELECT rr.reader_id, SUM(v.accrued_fine) AS overdue_amount,
                     COUNT(*) AS overdue_count
                FROM v_overdue_borrow v
                JOIN reader rr ON rr.reader_no = v.reader_no
               GROUP BY rr.reader_id
          ) o ON o.reader_id = r.reader_id
         WHERE r.status <> '注销'
    """
    args = []
    if reader_no:
        sql += " AND r.reader_no = %s"
        args.append(reader_no)
    if not include_zero:
        sql += " HAVING total_due > 0"
    sql += " ORDER BY total_due DESC, r.reader_no"
    return db.query(sql, args)


def current_overdue_details(reader_no=""):
    """当前逾期未还的书，每天按 0.10 元累计，还书时才生成 fine 记录。"""
    sql = """
        SELECT borrow_id, reader_no, reader_name, title, barcode,
               due_date, overdue_days, accrued_fine AS fine_amount
          FROM v_overdue_borrow
    """
    args = []
    if reader_no:
        sql += " WHERE reader_no = %s"
        args.append(reader_no)
    sql += " ORDER BY overdue_days DESC, due_date"
    return db.query(sql, args)


def unpaid_fines(reader_no=""):
    """馆员罚款登记页：只列未缴记录，可带学号筛选。"""
    sql = """
        SELECT f.fine_id, f.amount, f.fine_date, r.reader_no, r.name AS reader_name,
               b.title, bc.barcode
          FROM fine f
          JOIN borrow_record br ON br.borrow_id = f.borrow_id
          JOIN reader r         ON r.reader_id = br.reader_id
          JOIN book_copy bc     ON bc.barcode = br.barcode
          JOIN book b           ON b.isbn = bc.isbn
         WHERE f.status = '未缴'
    """
    args = []
    if reader_no:
        sql += " AND r.reader_no LIKE %s"
        args.append(_like(reader_no))
    sql += " ORDER BY f.fine_date DESC, f.fine_id"
    return db.query(sql, args)


def pay_fine(fine_id, librarian_id):
    """调 C 的 sp_pay_fine：馆员校验、重复缴费判断和资格恢复都交给过程。"""
    outputs = db.call_procedure(
        "sp_pay_fine",
        [int(fine_id), librarian_id, None, None, None],
    )
    # OUT 依次为金额 / 结果码 / 说明
    return outputs[1] == "OK", _proc_message(outputs[1], outputs[2])


def expire_reservations():
    """调用 C 的 sp_expire_reservations：处理超期未审核和通过后超期未借的预约。"""
    db.call_procedure("sp_expire_reservations", [])
    return "成功：已处理超过 3 个月未审核和超过 3 天未到馆借书的预约"


def refresh_reservations():
    """页面查询预约前先跑一次 C 的超时清理过程，保证自动失败/失效状态及时显示。"""
    db.call_procedure("sp_expire_reservations", [])


def list_reservations(reader_id=None):
    """馆员看全部预约；读者传入 reader_id 时只看自己的预约申请。"""
    refresh_reservations()
    sql = """
        SELECT rv.resv_id, rv.reader_id, r.reader_no, r.name AS reader_name,
               rv.isbn, b.title, rv.resv_date, rv.queue_no, rv.available_date, rv.status,
               DATE_ADD(rv.resv_date, INTERVAL 3 MONTH) AS approve_deadline,
               GREATEST(DATEDIFF(DATE_ADD(rv.resv_date, INTERVAL 3 MONTH), NOW()), 0) AS approve_days_left,
               DATE_ADD(rv.available_date, INTERVAL 3 DAY) AS pickup_deadline,
               GREATEST(DATEDIFF(DATE_ADD(rv.available_date, INTERVAL 3 DAY), NOW()), 0) AS pickup_days_left
          FROM reservation rv
          JOIN reader r ON r.reader_id = rv.reader_id
          JOIN book b ON b.isbn = rv.isbn
    """
    args = []
    if reader_id is not None:
        sql += " WHERE rv.reader_id = %s"
        args.append(int(reader_id))
    sql += """
         ORDER BY CASE rv.status WHEN '待审核' THEN 0 WHEN '已通过' THEN 1 ELSE 2 END,
                  rv.resv_date DESC, rv.resv_id DESC
    """
    return db.query(sql, args)


def approve_reservation(resv_id, librarian_id):
    """调 C 的 sp_approve_reservation：OUT 依次为保留条码 / 结果码 / 说明。"""
    outputs = db.call_procedure(
        "sp_approve_reservation",
        [int(resv_id), librarian_id, None, None, None],
    )
    return outputs[1] == "OK", _proc_message(outputs[1], outputs[2])


def reject_reservation(resv_id, librarian_id):
    """调 C 的 sp_reject_reservation：OUT 依次为结果码 / 说明。"""
    outputs = db.call_procedure(
        "sp_reject_reservation",
        [int(resv_id), librarian_id, None, None],
    )
    return outputs[0] == "OK", _proc_message(outputs[0], outputs[1])


def cancel_reservation(resv_id, reader_id):
    """读者取消本人的待审核或已通过预约；已通过时释放在馆预约保留副本。"""
    try:
        resv_id = int(resv_id)
        reader_id = int(reader_id)
    except (TypeError, ValueError):
        return False, "失败：预约编号或读者身份无效"
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT resv_id, reader_id, status, isbn
                     FROM reservation WHERE resv_id = %s FOR UPDATE""",
                (resv_id,),
            )
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return False, "失败：预约记录不存在"
            if int(row["reader_id"]) != reader_id:
                conn.rollback()
                return False, "失败：只能取消本人的预约"
            if row["status"] not in ("待审核", "已通过"):
                conn.rollback()
                return False, f"失败：当前预约状态（{row['status']}）不能取消"
            isbn = row["isbn"]
            previous_status = row["status"]
            cur.execute("SELECT isbn FROM book WHERE isbn = %s FOR UPDATE", (isbn,))
            cur.execute("UPDATE reservation SET status = '已取消' WHERE resv_id = %s", (resv_id,))
            released = 0
            if previous_status == "已通过":
                cur.execute(
                    "SELECT COUNT(*) AS n FROM reservation WHERE isbn = %s AND status = '已通过'",
                    (isbn,),
                )
                approved_count = cur.fetchone()["n"]
                cur.execute(
                    "SELECT COUNT(*) AS n FROM book_copy WHERE isbn = %s AND status = '预约保留'",
                    (isbn,),
                )
                reserved_count = cur.fetchone()["n"]
                release_count = max(reserved_count - approved_count, 0)
                while release_count > 0:
                    cur.execute(
                        """SELECT barcode FROM book_copy
                            WHERE isbn = %s AND status = '预约保留'
                            ORDER BY in_date, barcode LIMIT 1 FOR UPDATE""",
                        (isbn,),
                    )
                    copy_row = cur.fetchone()
                    if not copy_row:
                        break
                    cur.execute(
                        "UPDATE book_copy SET status = '在馆' WHERE barcode = %s",
                        (copy_row["barcode"],),
                    )
                    release_count -= 1
                    released += 1
            conn.commit()
            message = "成功：预约已取消，馆员端会显示预约取消"
            if released:
                message += f"，已释放在馆副本 {released} 本"
            return True, message
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------- 站内消息（邮箱式收发） ----------------

def list_reader_contacts():
    """可接收馆员/管理员消息的读者账号列表。"""
    return db.query("""
        SELECT u.user_id, u.display_name, u.account, u.ref_id, r.reader_no, r.name AS reader_name
          FROM sys_user u
          LEFT JOIN reader r ON r.reader_id = CAST(u.ref_id AS UNSIGNED)
         WHERE u.role = '读者' AND u.status = '正常'
         ORDER BY u.display_name, u.user_id
    """)


def list_staff_contacts(exclude_user_id=None):
    """馆员、系统管理员账号列表；传 exclude_user_id 时排除当前登录账号。"""
    sql = """
        SELECT u.user_id, u.display_name, u.account, u.role, u.ref_id
          FROM sys_user u
         WHERE u.role IN ('馆员', '系统管理员') AND u.status = '正常'
    """
    args = []
    if exclude_user_id is not None:
        sql += " AND u.user_id <> %s"
        args.append(int(exclude_user_id))
    sql += " ORDER BY FIELD(u.role, '馆员', '系统管理员'), u.display_name, u.user_id"
    return db.query(sql, args)


def list_librarian_contacts():
    """读者发消息时可选的馆员/系统管理员账号列表。"""
    return list_staff_contacts()


def list_all_contacts(exclude_user_id=None):
    """所有正常账号（读者 + 馆员 + 系统管理员），用于校验收件人和全选群发。"""
    sql = """
        SELECT u.user_id, u.display_name, u.account, u.role, u.ref_id, r.reader_no
          FROM sys_user u
          LEFT JOIN reader r ON r.reader_id = CAST(u.ref_id AS UNSIGNED)
         WHERE u.status = '正常'
    """
    args = []
    if exclude_user_id is not None:
        sql += " AND u.user_id <> %s"
        args.append(int(exclude_user_id))
    sql += " ORDER BY FIELD(u.role, '馆员', '系统管理员', '读者'), u.display_name, u.user_id"
    return db.query(sql, args)


def send_message(sender, recipient_ids, subject, content):
    """发一条消息给一个或多个收件人，主题、正文和收件人合法性在这里校验。"""
    subject = (subject or "").strip()
    content = (content or "").strip()
    if not 1 <= len(subject) <= 100:
        raise ValueError("请填写 1 至 100 个字符的消息主题")
    if not 1 <= len(content) <= 2000:
        raise ValueError("请填写 1 至 2000 个字符的消息正文")
    ids = []
    for rid in recipient_ids:
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            raise ValueError("请选择有效的收件人")
        if rid not in ids:
            ids.append(rid)
    if not ids:
        raise ValueError("请选择收件人")
    if sender["role"] == "读者":
        allowed = {int(row["user_id"]) for row in list_staff_contacts()}
    else:
        # 馆员和系统管理员可以给其他馆员、系统管理员和任意读者发消息，但不能发给自己。
        allowed = {
            int(row["user_id"])
            for row in list_all_contacts(exclude_user_id=sender["user_id"])
        }
    if any(rid not in allowed for rid in ids):
        raise ValueError("收件人不存在或不允许向该账号发送消息")
    conn = db.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO message (sender_user_id, sender_name, sender_role, subject, content)
                   VALUES (%s, %s, %s, %s, %s)""",
                (sender["user_id"], sender["display_name"], sender["role"], subject, content),
            )
            message_id = cur.lastrowid
            cur.executemany(
                "INSERT INTO message_recipient (message_id, recipient_user_id) VALUES (%s, %s)",
                [(message_id, rid) for rid in ids],
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return message_id, len(ids)


def list_inbox(user_id):
    """收件箱：当前账号收到的全部消息，按时间倒序。"""
    return db.query("""
        SELECT m.message_id, m.sender_user_id, m.sender_name, m.sender_role,
               m.subject, m.content, m.sent_at, mr.read_at
          FROM message_recipient mr
          JOIN message m ON m.message_id = mr.message_id
         WHERE mr.recipient_user_id = %s
         ORDER BY m.sent_at DESC, m.message_id DESC
    """, (int(user_id),))


def list_outbox(user_id):
    """发件箱：当前账号发出的历史消息，带收件人、已读人数统计。"""
    return db.query("""
        SELECT m.message_id, m.subject, m.content, m.sent_at, m.sender_role,
               (SELECT COUNT(*) FROM message_recipient mr
                 WHERE mr.message_id = m.message_id) AS recipient_count,
               (SELECT COUNT(*) FROM message_recipient mr
                 WHERE mr.message_id = m.message_id AND mr.read_at IS NOT NULL) AS read_count,
               (SELECT GROUP_CONCAT(u.display_name ORDER BY u.display_name SEPARATOR '、')
                  FROM message_recipient mr
                  JOIN sys_user u ON u.user_id = mr.recipient_user_id
                 WHERE mr.message_id = m.message_id) AS recipient_names
          FROM message m
         WHERE m.sender_user_id = %s
         ORDER BY m.sent_at DESC, m.message_id DESC
    """, (int(user_id),))


def unread_message_count(user_id):
    rows = db.query(
        """SELECT COUNT(*) AS n FROM message_recipient
            WHERE recipient_user_id = %s AND read_at IS NULL""",
        (int(user_id),),
    )
    return rows[0]["n"] if rows else 0


def get_message_detail(message_id, user_id):
    """查看消息详情：仅发件人或收件人可看；收件人首次打开时登记已读时间。"""
    rows = db.query(
        """SELECT m.message_id, m.sender_user_id, m.sender_name, m.sender_role,
                  m.subject, m.content, m.sent_at,
                  (SELECT mr.read_at FROM message_recipient mr
                    WHERE mr.message_id = m.message_id AND mr.recipient_user_id = %s) AS read_at,
                  EXISTS (SELECT 1 FROM message_recipient mr
                           WHERE mr.message_id = m.message_id AND mr.recipient_user_id = %s) AS is_recipient
             FROM message m
            WHERE m.message_id = %s""",
        (int(user_id), int(user_id), int(message_id)),
    )
    if not rows:
        return None
    message = rows[0]
    is_sender = int(message["sender_user_id"]) == int(user_id)
    is_recipient = bool(message["is_recipient"])
    if not is_sender and not is_recipient:
        return None
    if is_recipient and message["read_at"] is None:
        db.execute(
            """UPDATE message_recipient SET read_at = NOW()
                WHERE message_id = %s AND recipient_user_id = %s AND read_at IS NULL""",
            (int(message_id), int(user_id)),
        )
        message["read_at"] = db.query(
            """SELECT read_at FROM message_recipient
                WHERE message_id = %s AND recipient_user_id = %s""",
            (int(message_id), int(user_id)),
        )[0]["read_at"]
    recipients = []
    if is_sender:
        recipients = db.query(
            """SELECT u.user_id, u.display_name, u.role, u.account, mr.read_at
                 FROM message_recipient mr
                 JOIN sys_user u ON u.user_id = mr.recipient_user_id
                WHERE mr.message_id = %s
                ORDER BY u.display_name, u.user_id""",
            (int(message_id),),
        )
    return {
        "message": message,
        "is_sender": is_sender,
        "is_recipient": is_recipient,
        "recipients": recipients,
    }
