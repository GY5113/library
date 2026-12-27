"""D 端自测：正常流程和几个常见异常分支。

运行前建议先重新执行 schema.sql 和 sample_data.sql，
因为自测会真的借书、还书、续借、预约，改掉示例数据。
"""

import sys

import db
import services

PASS, FAIL = "PASS", "FAIL"
results = []


def check(label, condition, detail=""):
    results.append((label, bool(condition), detail))
    print(f"[{PASS if condition else FAIL}] {label}" + (f" — {detail}" if detail else ""))


def _reader_id(reader_no):
    return db.query("SELECT reader_id FROM reader WHERE reader_no = %s", (reader_no,))[0]["reader_id"]


def _check_over_limit():
    """访问学者最多借 2 册，借满后再借第三册，返回第三册的提示。"""
    reader_id = _reader_id("2026030101")
    barcodes = ("BK000007", "BK000008")
    borrowed = []
    try:
        for barcode in barcodes:
            if str(services.borrow("2026030101", barcode)).startswith("成功"):
                row = db.query(
                    """SELECT borrow_id FROM borrow_record
                        WHERE reader_id = %s AND barcode = %s AND status = '借出'
                        ORDER BY borrow_id DESC LIMIT 1""",
                    (reader_id, barcode),
                )[0]
                borrowed.append((row["borrow_id"], barcode))
        return services.borrow("2026030101", "BK000005")
    finally:
        for borrow_id, barcode in borrowed:
            db.execute("DELETE FROM borrow_record WHERE borrow_id = %s", (borrow_id,))
            db.execute("UPDATE book_copy SET status = '在馆' WHERE barcode = %s", (barcode,))


def _check_unpaid_fine():
    """临时把李娜的一笔罚款改成 10 元未缴，试完恢复原值。"""
    original = db.query("SELECT amount, pay_date, status FROM fine WHERE fine_id = 2")[0]
    try:
        db.execute(
            "UPDATE fine SET amount = %s, status = '未缴', pay_date = NULL WHERE fine_id = 2",
            (10.00,),
        )
        return services.borrow("2026010102", "BK000003")
    finally:
        db.execute(
            "UPDATE fine SET amount = %s, pay_date = %s, status = %s WHERE fine_id = 2",
            (original["amount"], original["pay_date"], original["status"]),
        )


def _check_renew():
    """临时把 borrow 4 的应还日挪到未来，避开样例数据日期过期导致的拒借。"""
    original = db.query(
        "SELECT due_date, renew_count FROM borrow_record WHERE borrow_id = 4"
    )[0]
    try:
        db.execute("UPDATE borrow_record SET due_date = DATE_ADD(CURDATE(), INTERVAL 10 DAY) WHERE borrow_id = 4")
        return services.renew(4)
    finally:
        db.execute(
            "UPDATE borrow_record SET due_date = %s, renew_count = %s WHERE borrow_id = 4",
            (original["due_date"], original["renew_count"]),
        )


def check_borrow_rejections():
    return [
        str(services.borrow("2025120301", "BK000005")),
        str(_check_over_limit()),
        str(services.borrow("2026010102", "BK000002")),
        str(_check_unpaid_fine()),
    ]


def main():
    created, skipped = db.bootstrap_if_needed()
    print("补建对象：", created or "无")
    print("已有对象：", skipped or "无")

    readers = services.list_readers()
    books = services.list_books()
    copies = services.list_copies()
    categories = services.list_categories()
    check("基础数据可读", len(readers) >= 10 and len(books) >= 10 and len(copies) >= 10 and len(categories) >= 5,
          f"读者{len(readers)} / 书目{len(books)} / 副本{len(copies)} / 分类{len(categories)}")

    admin = services.authenticate("admin", "123456")
    wrong = services.authenticate("admin", "wrong")
    import app as web
    reader_client = web.app.test_client()
    reader_client.post("/login", data={"account": "2026010101", "password": "123456"})
    denied = reader_client.get("/readers", follow_redirects=False).status_code == 302
    check("登录与角色权限", bool(admin) and admin["role"] == "系统管理员" and wrong is None and denied,
          f"管理员={bool(admin)}；错密码={bool(wrong)}；读者访问读者管理被拦={denied}")

    # BK000001 所属书目有 3 人排队预约且当前读者不是队首，BK000010 为预约保留副本，
    # 换用无有效预约的在馆副本 BK000003。
    before = db.query("SELECT COUNT(*) AS n FROM borrow_record")[0]["n"]
    msg = services.borrow("2026010102", "BK000003")
    after = db.query("SELECT COUNT(*) AS n FROM borrow_record")[0]["n"]
    copy_status = db.query("SELECT status FROM book_copy WHERE barcode = %s", ("BK000003",))[0]["status"]
    check("正常借书", str(msg).startswith("成功") and after == before + 1 and copy_status == "借出",
          f"{msg}；副本状态={copy_status}")

    msg, fine = services.return_book("BK000003")
    copy_status = db.query("SELECT status FROM book_copy WHERE barcode = %s", ("BK000003",))[0]["status"]
    check("正常还书", str(msg).startswith("成功") and copy_status in ("在馆", "预约保留"),
          f"{msg}；副本状态={copy_status}")

    messages = check_borrow_rejections()
    keywords = ["账户状态", "可借册数上限", "已借出", "未缴罚款"]
    check("借书异常拒借", all(k in m for k, m in zip(keywords, messages)), " / ".join(messages))

    overdue = services.overdue_list()
    check("逾期视图可读", len(overdue) >= 2, f"逾期记录 {len(overdue)} 条")

    msg = _check_renew()
    check("正常续借", str(msg).startswith("成功"), str(msg))

    msg = services.reserve("2026010102", "9787302303286")
    check("正常预约", str(msg).startswith("成功"), str(msg))

    stat = services.borrow_stat()
    rank = services.borrow_rank(5)
    check("统计视图可读", len(stat) >= 10 and len(rank) == 5,
          f"统计行 {len(stat)} / 排行 {len(rank)}")

    unpaid = services.unpaid_fines()
    owed = services.owed_by_reader()
    overdue_details = services.current_overdue_details()
    summed_ok = all((row["fine_count"] > 0 or row["overdue_count"] > 0)
                    and abs(float(row["total_due"]) - float(row["generated_amount"]) - float(row["overdue_amount"])) < 0.001
                    for row in owed)
    paid_rows = db.query("SELECT fine_id FROM fine WHERE status = '已缴' LIMIT 1")
    if paid_rows:
        paid_ok, paid_msg = services.pay_fine(paid_rows[0]["fine_id"], "L002")
    else:
        paid_ok, paid_msg = False, "没有已缴样例"
    check("欠费汇总与罚款登记", bool(unpaid) and bool(owed) and summed_ok and not paid_ok and "已缴纳" in paid_msg,
          f"欠费读者 {len(owed)} 人；当前逾期明细 {len(overdue_details)} 条；重复登记提示={paid_msg}")

    failed = [label for label, ok, _ in results if not ok]
    print("-" * 52)
    print(f"自测结果：{len(results) - len(failed)} 项通过，{len(failed)} 项未通过")
    if failed:
        print("未通过：", "；".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
