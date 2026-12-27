"""校园图书借阅管理系统 · D 端应用入口。

启动：python app.py
首次启动会检查 sys_user 和站内消息表，缺了就补建；视图、过程和函数由 C 的 advanced.sql 提供。
"""

import os
from datetime import date, datetime
from decimal import Decimal
from secrets import compare_digest, token_urlsafe
from threading import Condition, RLock
from urllib.parse import urlencode

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask.sessions import SecureCookieSessionInterface

from pymysql import MySQLError

import backup
import db
import services
from config import SECRET_KEY

app = Flask(__name__)
app.secret_key = SECRET_KEY

# ---------------- 多线程/多标签页会话隔离 ----------------
# Flask 默认把登录状态写在同域名共享的 Cookie 里，同一浏览器多个标签页会互相覆盖身份。
# 这里给每个标签页分配独立 sid 并放在 URL 查询参数中，会话保存在服务端内存并按 sid 隔离；
# 不带 sid 的脚本/测试客户端继续沿用原来的 Cookie 会话，保持现有接口兼容。
_TAB_SESSIONS = {}
_TAB_SESSIONS_LOCK = RLock()
_TAB_SID_LIMIT = 64


def _new_tab_sid():
    return token_urlsafe(18)


def _valid_tab_sid(value):
    if not value or len(value) > _TAB_SID_LIMIT:
        return None
    if all(ch.isalnum() or ch in "-_" for ch in value):
        return value
    return None


def _request_tab_sid():
    raw = request.args.get("sid")
    if not raw and request.method not in ("GET", "HEAD"):
        raw = request.form.get("sid")
    if not raw:
        raw = request.headers.get("X-Tab-Sid")
    return _valid_tab_sid(raw)


def _is_browser_navigation():
    if request.method != "GET" or request.endpoint == "static":
        return False
    user_agent = request.headers.get("User-Agent", "")
    accept = request.headers.get("Accept", "")
    return "mozilla" in user_agent.lower() and "text/html" in accept.lower()


class TabSessionInterface(SecureCookieSessionInterface):
    """带 sid 的请求按标签页读写服务端会话；没有 sid 时沿用 Flask Cookie 会话。"""

    def open_session(self, app, request):
        sid = _request_tab_sid()
        if not sid:
            return super().open_session(app, request)
        with _TAB_SESSIONS_LOCK:
            data = _TAB_SESSIONS.get(sid)
            stored = dict(data) if data else {}
        session_obj = self.session_class(stored)
        session_obj._tab_sid = sid
        return session_obj

    def save_session(self, app, session, response):
        sid = getattr(session, "_tab_sid", None)
        if not sid:
            return super().save_session(app, session, response)
        with _TAB_SESSIONS_LOCK:
            _TAB_SESSIONS[sid] = dict(session)
        return None


app.session_interface = TabSessionInterface()

_schema_checked = False
_schema_lock = RLock()


def ensure_database_ready():
    """无论用 python app.py 还是 flask run 启动，首次请求前都补建缺失对象并执行结构升级。"""
    global _schema_checked
    if _schema_checked:
        return
    with _schema_lock:
        if not _schema_checked:
            db.bootstrap_if_needed()
            _schema_checked = True


_maintenance = Condition()
_active_requests = 0
_restoring = False

PUBLIC_ENDPOINTS = {"login", "static", "logout", "new_session"}
STAFF_ENDPOINTS = {
    "readers", "reader_new", "reader_edit", "reader_delete", "reader_types",
    "book_new", "book_edit", "book_delete",
    "copy_new", "copy_status", "copy_delete",
    "categories", "category_edit", "category_delete",
    "do_borrow", "do_return", "do_expire_reservations", "stats", "fines", "pay_fine",
    "approve_reservation", "reject_reservation",
    "approve_renewal", "reject_renewal",
    "record_overdue_reminder",
    "api_readers", "api_categories", "api_overdue", "api_borrow_stat", "api_rank",
    "api_category_summary",
    "api_do_borrow", "api_do_return", "api_expire_reservations",
    "api_fines", "api_fines_detail", "api_pay_fine",
}


def _deny(message, logged_in):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "message": message}), 403
    flash(message, "err")
    return redirect(url_for("index" if logged_in else "login"))


@app.before_request
def ensure_database_schema():
    if request.endpoint != "static":
        ensure_database_ready()
    return None


@app.before_request
def prepare_tab_session():
    # 浏览器直接打开新标签页时没有 sid：分配一个全新 sid 再重定向，
    # 这样同一浏览器的不同标签页各自拥有独立的登录身份。
    if request.endpoint == "static":
        return None
    sid = _request_tab_sid()
    if sid:
        g.tab_sid = sid
        return None
    if _is_browser_navigation():
        query = request.args.to_dict(flat=True)
        query["sid"] = _new_tab_sid()
        return redirect(f"{request.path}?{urlencode(query)}")
    return None


@app.url_defaults
def add_tab_sid(endpoint, values):
    if endpoint == "static" or values.get("sid"):
        return
    sid = getattr(g, "tab_sid", None)
    if sid:
        values["sid"] = sid


@app.before_request
def require_login():
    global _active_requests
    if request.endpoint != "static":
        with _maintenance:
            if _restoring:
                abort(503, "数据库正在恢复，请稍后再试。")
            _active_requests += 1
            g.database_request = True
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    user = session.get("user")
    if not user:
        return _deny("请先登录后再使用系统", False)
    if user.get("role") == "读者" and request.endpoint in STAFF_ENDPOINTS:
        return _deny("当前角色不能访问该功能", True)
    return None


@app.teardown_request
def finish_request(_error):
    global _active_requests
    if g.pop("database_request", False):
        with _maintenance:
            _active_requests -= 1
            _maintenance.notify_all()


@app.context_processor
def inject_current_user():
    return {
        "current_user": session.get("user"),
        "tab_sid": getattr(g, "tab_sid", None),
    }


def _jsonable(value):
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _flash_result(message):
    ok = str(message).startswith("成功")
    flash(message, "ok" if ok else "err")
    return ok


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = services.authenticate(
            request.form.get("account", ""),
            request.form.get("password", ""),
        )
        if not user:
            flash("账号或密码错误", "err")
        else:
            session["user"] = user
            flash(f"欢迎，{user['display_name']}", "ok")
            return redirect(url_for("index"))
    return render_template("login.html")


@app.route("/new-session")
def new_session():
    """在新标签页打开本地址即可获得独立会话，用来同时登录不同身份。"""
    return redirect(url_for("login"))


@app.route("/logout")
def logout():
    session.pop("user", None)
    session.pop("overdue_edit_token", None)
    flash("已退出登录", "ok")
    return redirect(url_for("login"))


@app.route("/")
def index():
    user = session["user"]
    reader_no = user["reader_no"] if user["role"] == "读者" else ""
    owed_rows = services.owed_by_reader(reader_no, include_zero=True)
    return render_template(
        "dashboard.html",
        counts=services.dashboard_counts(),
        overdue=services.overdue_list()[:5],
        rank=services.borrow_rank(5),
        categories=services.list_categories(),
        types=services.list_reader_types(),
        my_owed=owed_rows[0] if owed_rows else None,
        my_overdue=services.current_overdue_details(reader_no) if reader_no else [],
        pending_renewals=services.pending_renewal_count(),
    )


# ---------------- 数据库备份与恢复 ----------------

@app.route("/backups", methods=["GET", "POST"])
def backups():
    global _restoring, _schema_checked
    if session["user"].get("role") != "系统管理员":
        abort(403)
    token = session.get("backup_token")
    if request.method == "POST":
        if not token or not compare_digest(request.form.get("token", "").encode(), token.encode()):
            abort(400)
        action = request.form.get("action")
        try:
            if action == "backup":
                filename = backup.create_backup()
                flash(f"备份成功：{filename}", "ok")
            elif action == "roundtrip_category":
                path, rows = backup.export_and_restore_category()
                flash(f"已导出分类表到 MySQL 服务器的 {path}，"
                      f"恢复到 {backup.CATEGORY_LAB}.category，共 {rows} 条，核对通过。", "ok")
            elif action == "restore":
                if request.form.get("confirm_restore") != "yes":
                    flash("请确认覆盖当前业务数据。", "err")
                else:
                    with _maintenance:
                        if _restoring:
                            abort(503, "数据库正在恢复，请稍后再试。")
                        _restoring = True
                    try:
                        with _maintenance:
                            if not _maintenance.wait_for(lambda: _active_requests == 1, timeout=15):
                                raise backup.BackupError("还有业务请求在执行，请稍后重试。")
                        snapshot = backup.restore_backup(request.form.get("filename", ""))
                        # 恢复的是历史备份，重新检查 D 的对象与结构升级，避免旧备份缺少新表/新状态约束。
                        _schema_checked = False
                        ensure_database_ready()
                        flash(f"业务库恢复成功。恢复前的备份：{snapshot}", "ok")
                        session.pop("user", None)
                        session.pop("backup_token", None)
                        return redirect(url_for("login"))
                    finally:
                        with _maintenance:
                            _restoring = False
            else:
                abort(400)
        except (backup.BackupError, MySQLError, OSError) as exc:
            flash(f"操作失败：{exc}", "err")
        return redirect(url_for("backups"))

    if not token:
        token = token_urlsafe(32)
        session["backup_token"] = token
    try:
        files = backup.list_backups()
    except (backup.BackupError, OSError) as exc:
        files = []
        flash(f"无法读取备份列表：{exc}", "err")
    return render_template("backups.html", files=files, backup_token=token)


# ---------------- 读者 ----------------

@app.route("/readers")
def readers():
    rows = services.list_readers(
        request.args.get("q", ""),
        request.args.get("status", ""),
    )
    return render_template(
        "readers.html",
        rows=rows,
        q=request.args.get("q", ""),
        status=request.args.get("status", ""),
        types=services.list_reader_types(),
    )


@app.route("/readers/new", methods=["GET", "POST"])
def reader_new():
    if request.method == "POST":
        try:
            services.create_reader(request.form)
            flash("读者已添加", "ok")
            return redirect(url_for("readers"))
        except Exception as exc:
            flash(f"添加失败：{exc}", "err")
    return render_template(
        "reader_form.html",
        reader=None,
        types=services.list_reader_types(),
    )


@app.route("/readers/<int:reader_id>/edit", methods=["GET", "POST"])
def reader_edit(reader_id):
    reader = services.get_reader(reader_id)
    if reader is None:
        flash("读者不存在", "err")
        return redirect(url_for("readers"))
    if request.method == "POST":
        try:
            services.update_reader(reader_id, request.form)
            flash("读者信息已更新", "ok")
            return redirect(url_for("readers"))
        except Exception as exc:
            flash(f"修改失败：{exc}", "err")
    return render_template(
        "reader_form.html",
        reader=reader,
        types=services.list_reader_types(),
    )


@app.route("/readers/<int:reader_id>/delete", methods=["POST"])
def reader_delete(reader_id):
    ok, message = services.delete_reader(reader_id)
    flash(message, "ok" if ok else "err")
    return redirect(url_for("readers"))


@app.route("/reader-types")
def reader_types():
    return render_template("reader_types.html", rows=services.list_reader_types())


# ---------------- 图书 ----------------

@app.route("/books")
def books():
    rows = services.list_books(
        q=request.args.get("q", ""),
        isbn=request.args.get("isbn", ""),
        title=request.args.get("title", ""),
        author=request.args.get("author", ""),
        category_id=request.args.get("category_id", ""),
    )
    return render_template(
        "books.html",
        rows=rows,
        args=request.args,
        categories=services.list_categories(),
    )


@app.route("/books/new", methods=["GET", "POST"])
def book_new():
    if request.method == "POST":
        try:
            services.create_book(request.form)
            flash("书目已添加", "ok")
            return redirect(url_for("books"))
        except Exception as exc:
            flash(f"添加失败：{exc}", "err")
    return render_template(
        "book_form.html",
        book=None,
        categories=services.list_categories(),
    )


@app.route("/books/<isbn>/edit", methods=["GET", "POST"])
def book_edit(isbn):
    book = services.get_book(isbn)
    if book is None:
        flash("书目不存在", "err")
        return redirect(url_for("books"))
    if request.method == "POST":
        try:
            services.update_book(isbn, request.form)
            flash("书目已更新", "ok")
            return redirect(url_for("books"))
        except Exception as exc:
            flash(f"修改失败：{exc}", "err")
    return render_template(
        "book_form.html",
        book=book,
        categories=services.list_categories(),
    )


@app.route("/books/<isbn>/delete", methods=["POST"])
def book_delete(isbn):
    ok, message = services.delete_book(isbn)
    flash(message, "ok" if ok else "err")
    return redirect(url_for("books"))


@app.route("/copies")
def copies():
    return render_template(
        "copies.html",
        rows=services.list_copies(
            isbn=request.args.get("isbn", ""),
            q=request.args.get("q", ""),
        ),
        isbn=request.args.get("isbn", ""),
        q=request.args.get("q", ""),
        books=services.list_books(),
    )


@app.route("/copies/new", methods=["POST"])
def copy_new():
    try:
        services.create_copy(request.form)
        flash("副本已添加", "ok")
    except Exception as exc:
        flash(f"添加失败：{exc}", "err")
    return redirect(url_for("copies"))


@app.route("/copies/<barcode>/status", methods=["POST"])
def copy_status(barcode):
    try:
        services.update_copy_status(barcode, request.form["status"])
        flash("副本状态已更新", "ok")
    except Exception as exc:
        flash(f"更新失败：{exc}", "err")
    return redirect(url_for("copies"))


@app.route("/copies/<barcode>/delete", methods=["POST"])
def copy_delete(barcode):
    ok, message = services.delete_copy(barcode)
    flash(message, "ok" if ok else "err")
    return redirect(url_for("copies"))


@app.route("/categories", methods=["GET", "POST"])
def categories():
    if request.method == "POST":
        try:
            services.create_category(request.form)
            flash("分类已添加", "ok")
        except Exception as exc:
            flash(f"添加失败：{exc}", "err")
        return redirect(url_for("categories"))
    return render_template("categories.html", rows=services.list_categories())


@app.route("/categories/<category_id>/edit", methods=["POST"])
def category_edit(category_id):
    try:
        services.update_category(category_id, request.form)
        flash("分类已更新", "ok")
    except Exception as exc:
        flash(f"修改失败：{exc}", "err")
    return redirect(url_for("categories"))


@app.route("/categories/<category_id>/delete", methods=["POST"])
def category_delete(category_id):
    ok, message = services.delete_category(category_id)
    flash(message, "ok" if ok else "err")
    return redirect(url_for("categories"))


# ---------------- 业务接口（调用 C 的存储过程） ----------------

@app.route("/borrow", methods=["POST"])
def do_borrow():
    try:
        message = services.borrow(request.form["reader_no"], request.form["barcode"])
    except Exception as exc:
        message = f"失败：接口调用异常，{exc}"
    _flash_result(message)
    return redirect(url_for("index"))


@app.route("/return", methods=["POST"])
def do_return():
    try:
        message, _fine = services.return_book(request.form["barcode"])
    except Exception as exc:
        message = f"失败：接口调用异常，{exc}"
    _flash_result(message)
    return redirect(url_for("index"))


@app.route("/renew", methods=["POST"])
def do_renew():
    # 续借只能走“读者申请 → 馆员审核同意 → 系统自动续借”的流程，禁止直接办理。
    _flash_result("失败：续借须由读者提交续借申请，经馆员审核同意后由系统自动办理")
    return redirect(url_for("index"))


@app.route("/reserve", methods=["POST"])
def do_reserve():
    try:
        user = session["user"]
        reader_no = user["reader_no"] if user["role"] == "读者" else request.form["reader_no"]
        message = services.reserve(reader_no, request.form["isbn"])
    except Exception as exc:
        message = f"失败：接口调用异常，{exc}"
    _flash_result(message)
    return redirect(url_for("index"))


@app.route("/reservations/expire", methods=["POST"])
def do_expire_reservations():
    try:
        message = services.expire_reservations()
    except Exception as exc:
        message = f"失败：接口调用异常，{exc}"
    _flash_result(message)
    return redirect(url_for("stats"))


# ---------------- 预约审核与我的预约 ----------------

@app.route("/reservations")
def reservations():
    user = session["user"]
    reader_id = user["reader_id"] if user["role"] == "读者" else None
    return render_template(
        "reservations.html",
        rows=services.list_reservations(reader_id),
        is_reader=user["role"] == "读者",
    )


@app.post("/reservations/<int:resv_id>/approve")
def approve_reservation(resv_id):
    try:
        ok, message = services.approve_reservation(resv_id, session["user"]["ref_id"])
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:resv_id>/reject")
def reject_reservation(resv_id):
    try:
        ok, message = services.reject_reservation(resv_id, session["user"]["ref_id"])
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:resv_id>/cancel")
def cancel_reservation(resv_id):
    user = session["user"]
    if user["role"] != "读者":
        flash("只有读者可以取消自己的预约", "err")
        return redirect(url_for("reservations"))
    try:
        ok, message = services.cancel_reservation(resv_id, user["reader_id"])
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("reservations"))


# ---------------- 续借申请与馆员审核 ----------------

@app.route("/renewals")
def renewals():
    user = session["user"]
    reader_id = user["reader_id"] if user["role"] == "读者" else None
    return render_template(
        "renewals.html",
        rows=services.list_renew_requests(reader_id),
        is_reader=user["role"] == "读者",
    )


@app.post("/renewals/apply")
def do_apply_renewal():
    user = session["user"]
    if user["role"] != "读者":
        flash("只有读者可以提交续借申请", "err")
        return redirect(url_for("renewals"))
    try:
        ok, message = services.apply_renewal(user["reader_id"], request.form.get("borrow_id"))
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("history"))


@app.post("/renewals/<int:request_id>/approve")
def approve_renewal(request_id):
    try:
        ok, message = services.approve_renewal(request_id, session["user"]["ref_id"])
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("renewals"))


@app.post("/renewals/<int:request_id>/reject")
def reject_renewal(request_id):
    try:
        ok, message = services.reject_renewal(request_id, session["user"]["ref_id"])
    except Exception as exc:
        ok, message = False, f"失败：接口调用异常，{exc}"
    flash(message, "ok" if ok else "err")
    return redirect(url_for("renewals"))


# ---------------- 站内消息 ----------------

@app.route("/messages")
def messages():
    user = session["user"]
    role = user["role"]
    if role == "读者":
        staff_contacts = services.list_staff_contacts()
        reader_contacts = []
    else:
        staff_contacts = services.list_staff_contacts(user["user_id"])
        reader_contacts = services.list_reader_contacts()
    return render_template(
        "messages.html",
        inbox=services.list_inbox(user["user_id"]),
        outbox=services.list_outbox(user["user_id"]),
        staff_contacts=staff_contacts,
        reader_contacts=reader_contacts,
        is_reader=role == "读者",
        is_admin=role == "系统管理员",
        unread=services.unread_message_count(user["user_id"]),
    )


@app.post("/messages/send")
def send_message():
    user = session["user"]
    try:
        raw_recipient = request.form.get("recipient", "").strip()
        if not raw_recipient:
            raise ValueError("请选择收件人")
        if raw_recipient == "all":
            raw_recipient = "group:readers"
        if raw_recipient.startswith("group:"):
            if user["role"] == "读者":
                raise ValueError("读者只能选择一位馆员发送消息")
            group = raw_recipient.split(":", 1)[1]
            if group == "readers":
                recipient_ids = [row["user_id"] for row in services.list_reader_contacts()]
            elif group == "librarians":
                if user["role"] != "系统管理员":
                    raise ValueError("只有系统管理员可以给全体馆员发送公告")
                recipient_ids = [
                    row["user_id"] for row in services.list_staff_contacts(user["user_id"])
                    if row["role"] == "馆员"
                ]
            elif group == "all":
                if user["role"] != "系统管理员":
                    raise ValueError("只有系统管理员可以给全体馆员和读者发送公告")
                recipient_ids = [
                    row["user_id"] for row in services.list_all_contacts(user["user_id"])
                ]
            else:
                raise ValueError("无效的收件人分组")
            if not recipient_ids:
                raise ValueError("该分组没有可发送的账号")
        else:
            recipient_ids = [raw_recipient]
        _message_id, count = services.send_message(
            user,
            recipient_ids,
            request.form.get("subject", ""),
            request.form.get("content", ""),
        )
        flash(f"消息已发送给 {count} 位收件人", "ok")
    except ValueError as exc:
        flash(str(exc), "err")
    except Exception as exc:
        app.logger.exception("发送站内消息失败：%s", exc)
        flash("发送失败，请稍后重试", "err")
    return redirect(url_for("messages"))


@app.route("/messages/<int:message_id>")
def message_detail(message_id):
    detail = services.get_message_detail(message_id, session["user"]["user_id"])
    if detail is None:
        flash("消息不存在或无权查看", "err")
        return redirect(url_for("messages"))
    return render_template("message_detail.html", **detail)


# ---------------- 查询统计 ----------------

@app.route("/stats")
def stats():
    if "overdue_edit_token" not in session:
        session["overdue_edit_token"] = token_urlsafe(24)
    return render_template(
        "stats.html",
        overdue=services.overdue_list(),
        stat=services.borrow_stat(),
        rank=services.borrow_rank(10),
        category_summary=services.category_borrow_summary(),
        overdue_edit_token=session["overdue_edit_token"],
    )


@app.post("/stats/overdue/<int:borrow_id>/reminder")
def record_overdue_reminder(borrow_id):
    token = session.get("overdue_edit_token")
    if not token or not compare_digest(request.form.get("token", "").encode(), token.encode()):
        abort(400)
    try:
        changed = services.record_overdue_reminder(borrow_id)
    except MySQLError:
        app.logger.exception("登记催还时间失败，借阅号 %s", borrow_id)
        flash("登记催还时间失败，请检查数据库连接和存储过程", "err")
    else:
        if changed:
            try:
                services.notify_overdue_reader(borrow_id, session["user"])
            except Exception as exc:
                app.logger.exception("发送催还通知失败，借阅号 %s", borrow_id)
                flash(f"已登记最近催还时间，但发送催还通知失败：{exc}", "err")
            else:
                flash("已登记最近催还时间，并已向读者发送站内催还通知", "ok")
        else:
            flash("未登记催还时间，请刷新并核对该笔借阅是否仍逾期", "err")
    return redirect(url_for("stats"))


@app.route("/history")
def history():
    user = session["user"]
    reader_no = user["reader_no"] if user["role"] == "读者" else request.args.get("reader_no", "")
    rows = services.borrow_history(reader_no, request.args.get("status", ""))
    reader_owed = None
    is_reader = user["role"] == "读者"
    if is_reader:
        owed_rows = services.owed_by_reader(user["reader_no"], include_zero=True)
        reader_owed = owed_rows[0] if owed_rows else None
    renew_rows = services.list_renew_requests(user["reader_id"] if is_reader else None)
    renew_map = {}
    for row in renew_rows:
        renew_map.setdefault(row["borrow_id"], row)
    return render_template(
        "history.html",
        rows=rows,
        reader_no=reader_no,
        status=request.args.get("status", ""),
        is_reader=is_reader,
        my_owed=reader_owed,
        renew_map=renew_map,
    )


@app.route("/fines")
def fines():
    reader_no = request.args.get("reader_no", "")
    return render_template(
        "fines.html",
        summary=services.owed_by_reader(reader_no),
        details=services.unpaid_fines(reader_no),
        overdue=services.current_overdue_details(reader_no),
        reader_no=reader_no,
    )


@app.route("/fines/<int:fine_id>/pay", methods=["POST"])
def pay_fine(fine_id):
    ok, message = services.pay_fine(fine_id, session["user"]["ref_id"])
    flash(message, "ok" if ok else "err")
    return redirect(url_for("fines"))


# ---------------- JSON 接口，给前端 E 调用 ----------------

@app.route("/api/readers")
def api_readers():
    rows = services.list_readers(request.args.get("q", ""), request.args.get("status", ""))
    return jsonify(_jsonable(rows))


@app.route("/api/books")
def api_books():
    rows = services.list_books(
        q=request.args.get("q", ""),
        isbn=request.args.get("isbn", ""),
        title=request.args.get("title", ""),
        author=request.args.get("author", ""),
        category_id=request.args.get("category_id", ""),
    )
    return jsonify(_jsonable(rows))


@app.route("/api/categories")
def api_categories():
    return jsonify(_jsonable(services.list_categories()))


@app.route("/api/copies")
def api_copies():
    return jsonify(_jsonable(services.list_copies(
        isbn=request.args.get("isbn", ""),
        q=request.args.get("q", ""),
    )))


@app.route("/api/borrow-records")
def api_borrow_records():
    user = session["user"]
    reader_no = user["reader_no"] if user["role"] == "读者" else request.args.get("reader_no", "")
    rows = services.borrow_history(reader_no, request.args.get("status", ""))
    return jsonify(_jsonable(rows))


@app.route("/api/fines")
def api_fines():
    return jsonify(_jsonable(services.owed_by_reader(request.args.get("reader_no", ""))))


@app.route("/api/fines/detail")
def api_fines_detail():
    return jsonify(_jsonable(services.unpaid_fines(request.args.get("reader_no", ""))))


@app.route("/api/fines/<int:fine_id>/pay", methods=["POST"])
def api_pay_fine(fine_id):
    ok, message = services.pay_fine(fine_id, session["user"]["ref_id"])
    return jsonify({"ok": ok, "message": message})


@app.route("/api/stats/overdue")
def api_overdue():
    return jsonify(_jsonable(services.overdue_list()))


@app.route("/api/stats/borrow")
def api_borrow_stat():
    return jsonify(_jsonable(services.borrow_stat()))


@app.route("/api/stats/rank")
def api_rank():
    return jsonify(_jsonable(services.borrow_rank(int(request.args.get("limit", 10)))))


@app.route("/api/stats/category")
def api_category_summary():
    return jsonify(_jsonable(services.category_borrow_summary()))


@app.route("/api/borrow", methods=["POST"])
def api_do_borrow():
    data = request.get_json(silent=True) or request.form
    message = services.borrow(data["reader_no"], data["barcode"])
    return jsonify({"ok": str(message).startswith("成功"), "message": message})


@app.route("/api/return", methods=["POST"])
def api_do_return():
    data = request.get_json(silent=True) or request.form
    message, fine = services.return_book(data["barcode"])
    return jsonify({
        "ok": str(message).startswith("成功"),
        "message": message,
        "fine": _jsonable(fine),
    })


@app.route("/api/renew", methods=["POST"])
def api_do_renew():
    message = "失败：读者不能自行续借，请提交续借申请并由馆员审核同意"
    return jsonify({"ok": False, "message": message}), 403


@app.route("/api/reserve", methods=["POST"])
def api_do_reserve():
    data = request.get_json(silent=True) or request.form
    user = session["user"]
    reader_no = user["reader_no"] if user["role"] == "读者" else data["reader_no"]
    message = services.reserve(reader_no, data["isbn"])
    return jsonify({"ok": str(message).startswith("成功"), "message": message})


@app.route("/api/reservations/expire", methods=["POST"])
def api_expire_reservations():
    try:
        message = services.expire_reservations()
    except Exception as exc:
        return jsonify({"ok": False, "message": f"失败：接口调用异常，{exc}"}), 500
    return jsonify({"ok": True, "message": message})


if __name__ == "__main__":
    if os.getenv("LIB_DB_BOOTSTRAP", "1") != "0":
        created, skipped = db.bootstrap_if_needed()
        print("补建对象：", created or "无")
        print("已有对象：", skipped or "无")
        print("新建登录账号：", services.sync_registered_accounts())
    else:
        print("已按 LIB_DB_BOOTSTRAP=0 跳过对象检查")
    # 即使跳过对象检查，也确保现有库的预约取消状态和续借申请索引已升级。
    db.migrate_if_needed()
    _schema_checked = True
    app.run(host="0.0.0.0", port=5000, debug=True, threaded=True)
