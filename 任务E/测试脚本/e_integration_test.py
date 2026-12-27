"""任务 E：校园图书借阅管理系统 集成测试脚本

用法（在本目录）：
    python e_integration_test.py

脚本会自动重置数据库、按顺序执行 32 条用例，结果写入同目录 test_result.json。
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

LIBRARY_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = Path(__file__).resolve().parent
D_DIR = LIBRARY_ROOT / "任务D"
C_DIR = LIBRARY_ROOT / "任务C"

sys.path.insert(0, str(D_DIR))

import db  # noqa: E402
import init_db  # noqa: E402
import services  # noqa: E402
from app import app  # noqa: E402
from config import DB_CONFIG  # noqa: E402

results = []


def record(cid, title, expected, actual, ok):
    results.append({
        "id": cid, "title": title, "expected": str(expected),
        "actual": str(actual), "pass": bool(ok),
    })
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {title}\n       预期：{expected}\n       实际：{actual}")


def reset_db():
    init_db.main()


def q(sql, args=None):
    return db.query(sql, args)


def one(sql, args=None):
    rows = q(sql, args)
    return rows[0] if rows else None


def main():
    reset_db()

    # ---------- A 环境与登录 ----------
    tables = q("""SELECT table_name AS t FROM information_schema.tables
                   WHERE table_schema = 'campus_library'""")
    names = {r["t"] for r in tables}
    need = {"reader_type", "category", "librarian", "reader", "book",
            "book_copy", "borrow_record", "reservation", "fine"}
    record("A1", "B 的 9 张业务表全部存在", "9 张表齐全", f"缺失：{sorted(need - names) or '无'}", need <= names)

    views = q("SELECT table_name AS t FROM information_schema.views WHERE table_schema='campus_library'")
    procs = q("SELECT routine_name AS n FROM information_schema.routines WHERE routine_schema='campus_library' AND routine_type='PROCEDURE'")
    funcs = q("SELECT routine_name AS n FROM information_schema.routines WHERE routine_schema='campus_library' AND routine_type='FUNCTION'")
    trgs = q("SELECT trigger_name AS n FROM information_schema.triggers WHERE trigger_schema='campus_library'")
    obj_ok = (len(views) == 2 and len(procs) == 11 and len(funcs) == 1 and len(trgs) == 8)
    record("A2", "C 的视图/过程/函数/触发器齐全", "2 视图 11 过程 1 函数 8 触发器",
           f"{len(views)} 视图 {len(procs)} 过程 {len(funcs)} 函数 {len(trgs)} 触发器", obj_ok)

    admin = services.authenticate("admin", "123456")
    wrong = services.authenticate("admin", "bad")
    reader_client = app.test_client()
    reader_client.post("/login", data={"account": "2026010101", "password": "123456"})
    denied = reader_client.get("/readers", follow_redirects=False).status_code == 302
    ok = bool(admin) and admin["role"] == "系统管理员" and wrong is None and denied
    record("A3", "登录与角色权限", "管理员登录成功；错密码拒绝；读者访问读者管理被拦截",
           f"管理员={bool(admin)}；错密码={wrong is None}；读者被拦={denied}", ok)

    # ---------- B 基础数据维护 ----------
    readers = services.list_readers()
    types = services.list_reader_types()
    ok = len(readers) == 10 and len(types) == 4 and types[0]["max_books"] == 5
    record("B1", "读者列表与类型额度", "10 名读者；4 种类型；本科 5 册",
           f"{len(readers)} 名读者；{len(types)} 种类型；本科 {types[0]['max_books']} 册", ok)

    services.create_reader({"reader_no": "2026999999", "name": "赵小明", "gender": "M",
                            "phone": "13900000000", "reg_date": "2026-12-10", "type_id": "1"})
    row = one("SELECT reader_id, type_id FROM reader WHERE reader_no='2026999999'")
    record("B2", "读者注册按类型赋额度", "新增成功，类型=本科生",
           f"reader_id={row['reader_id']}，type_id={row['type_id']}" if row else "未插入", bool(row) and row["type_id"] == 1)

    new_id = row["reader_id"]
    services.update_reader(new_id, {"reader_no": "2026999999", "name": "赵小明", "gender": "M",
                                    "phone": "13911112222", "reg_date": "2026-12-10",
                                    "status": "正常", "type_id": "1"})
    phone = one("SELECT phone FROM reader WHERE reader_id=%s", (new_id,))["phone"]
    record("B3", "读者信息修改", "电话更新为 13911112222", phone, phone == "13911112222")

    ok, msg = services.delete_reader(1)
    record("B4", "删除有在借图书的读者", "拒绝删除并提示在借", msg, (not ok) and "在借" in msg)

    hit = services.list_books(q="数据库")
    tp = services.list_books(category_id="TP311")
    ok = len(hit) == 2 and len(tp) == 3
    record("B5", "图书多条件检索", "关键字“数据库”2 条；TP311 分类 3 条",
           f"关键字 {len(hit)} 条；TP311 {len(tp)} 条", ok)

    # ---------- C 主业务链路 ----------
    msg = services.borrow("2026999999", "BK000003")
    br = one("""SELECT br.borrow_id, br.due_date, bc.status
                  FROM borrow_record br JOIN book_copy bc ON bc.barcode=br.barcode
                 WHERE br.reader_id=%s AND br.barcode='BK000003' AND br.status='借出'""", (new_id,))
    ok = msg.startswith("成功") and br and br["status"] == "借出" and (br["due_date"] - date.today()).days == 30
    record("C1", "正常借书（本科生 30 天）", "成功；副本借出；应还日期=今天+30 天",
           f"{msg}；状态={br['status'] if br else '-'}；应还={br['due_date'] if br else '-'}", bool(ok))

    borrow_id = br["borrow_id"]
    info = one("""SELECT rt.max_books,
                         (SELECT COUNT(*) FROM borrow_record WHERE reader_id=r.reader_id AND status='借出') AS active
                    FROM reader r JOIN reader_type rt ON rt.type_id=r.type_id
                   WHERE r.reader_id=%s""", (new_id,))
    ok = info["max_books"] == 5 and info["active"] == 1
    record("C2", "借阅额度与在借数展示", "上限 5 册，当前在借 1 册",
           f"上限 {info['max_books']} 册，在借 {info['active']} 册", ok)

    msg = services.renew(borrow_id)
    after = one("SELECT due_date, renew_count FROM borrow_record WHERE borrow_id=%s", (borrow_id,))
    ok = msg.startswith("成功") and after["renew_count"] == 1 and (after["due_date"] - br["due_date"]).days == 30
    record("C3", "续借顺延 30 天", "成功；续借次数 1；应还日期 +30 天",
           f"{msg}；次数={after['renew_count']}；新应还={after['due_date']}", bool(ok))

    msg, fine = services.return_book("BK000003")
    status = one("SELECT status FROM book_copy WHERE barcode='BK000003'")["status"]
    ok = msg.startswith("成功") and float(fine) == 0.0 and status == "在馆"
    record("C4", "正常还书（未逾期）", "成功；罚款 0.00；副本回到在馆",
           f"{msg}；罚款={fine}；状态={status}", bool(ok))

    due3 = one("SELECT due_date FROM borrow_record WHERE borrow_id=3")["due_date"]
    overdue_days3 = max((date.today() - due3).days, 0)
    expected_fine = (Decimal(overdue_days3) * Decimal("0.10")).quantize(Decimal("0.01"))
    msg, fine = services.return_book("BK000004")
    fine_row = one("SELECT amount, status FROM fine WHERE borrow_id=3")
    ok = (msg.startswith("成功") and Decimal(str(fine)) == expected_fine
          and fine_row and fine_row["status"] == "未缴"
          and Decimal(str(fine_row["amount"])) == expected_fine)
    record("C5", "逾期还书自动计罚款",
           f"成功；罚款 {expected_fine:.2f} 元（逾期 {overdue_days3} 天）；生成未缴罚款记录",
           f"{msg}；退回罚款={fine}；记录={dict(fine_row) if fine_row else None}", bool(ok))

    resv = one("SELECT status FROM reservation WHERE resv_id=5")
    copy = one("SELECT status FROM book_copy WHERE barcode='BK000004'")["status"]
    ok = resv["status"] == "待审核" and copy == "在馆"
    record("C6", "还书后副本回馆，等待馆员审核预约", "队首预约仍为待审核；副本回到在馆",
           f"预约={resv['status']}；副本={copy}", ok)

    # ---------- E 异常分支 ----------
    msg = services.borrow("2025120301", "BK000005")
    record("E1", "停借读者借书", "拒绝：读者账户状态不允许借书",
           msg, "失败" in msg and "账户状态" in msg)

    msg = services.borrow("2026010102", "BK000002")
    record("E2", "借已借出的副本", "拒绝：该副本已借出", msg, "失败" in msg and "已借出" in msg)

    services.borrow("2026030101", "BK000008")
    services.borrow("2026030101", "BK000005")
    msg = services.borrow("2026030101", "BK000003")
    ok = "失败" in msg and "上限" in msg
    # 清理测试借阅，恢复副本状态
    for bc in ("BK000008", "BK000005"):
        db.execute("DELETE FROM borrow_record WHERE barcode=%s AND status='借出'", (bc,))
        db.execute("UPDATE book_copy SET status='在馆' WHERE barcode=%s", (bc,))
    record("E3", "借满类型上限后再借（访问学者 2 册）", "拒绝：可借册数上限", msg, ok)

    msg = services.borrow("2026010101", "BK000001")
    record("E4", "有逾期未还时借书", "拒绝：存在逾期未还图书", msg, "失败" in msg and "逾期" in msg)

    db.execute("UPDATE fine SET amount=10.00 WHERE fine_id=4")
    msg = services.borrow("2026030101", "BK000003")
    db.execute("UPDATE fine SET amount=1.50 WHERE fine_id=4")
    record("E5", "未缴罚款达到 10 元时借书", "拒绝：未缴罚款累计达到 10 元",
           msg, "失败" in msg and "10 元" in msg)

    msg = services.renew(2)
    record("E6", "续借已归还的记录", "拒绝：该借阅记录已经归还", msg, "失败" in msg and "已经归还" in msg)

    due4 = one("SELECT due_date FROM borrow_record WHERE borrow_id=4")["due_date"]
    db.execute("UPDATE borrow_record SET due_date='2026-12-01' WHERE borrow_id=4")
    msg = services.renew(4)
    db.execute("UPDATE borrow_record SET due_date=%s WHERE borrow_id=4", (due4,))
    record("E7", "逾期图书续借", "拒绝：逾期图书不能续借", msg, "失败" in msg and "逾期" in msg)

    db.execute("UPDATE borrow_record SET due_date=DATE_ADD(CURDATE(), INTERVAL 10 DAY) WHERE borrow_id=4")
    db.execute("""INSERT INTO reservation (reader_id, isbn, resv_date, queue_no, status)
                  VALUES (9, '9787560080513', NOW(), 99, '待审核')""")
    msg = services.renew(4)
    db.execute("DELETE FROM reservation WHERE reader_id=9 AND queue_no=99")
    db.execute("UPDATE borrow_record SET due_date=%s WHERE borrow_id=4", (due4,))
    record("E8", "书目有有效预约时续借", "拒绝：存在有效预约，不能续借",
           msg, "失败" in msg and "预约" in msg)

    msg = services.reserve("2026010102", "9787111213826")
    record("E9", "同一读者重复预约", "拒绝：已有此书目的有效预约",
           msg, "失败" in msg and "有效预约" in msg)

    code = reader_client.get("/api/readers", follow_redirects=False).status_code
    record("E10", "读者越权访问馆员接口", "403", code, code == 403)

    msg = services.reserve("2026010102", "9787302629140")
    record("E11", "有在馆副本时预约", "拒绝：当前有在馆副本，可直接借阅",
           msg, "失败" in msg and "在馆副本" in msg)

    # ---------- C 主链路收尾：罚款缴纳 ----------
    ok, msg = services.pay_fine(3, "L002")
    f3 = one("SELECT status, pay_date FROM fine WHERE fine_id=3")
    r3 = one("SELECT status FROM reader WHERE reader_id=3")["status"]
    passed = ok and f3["status"] == "已缴" and f3["pay_date"] and r3 == "正常"
    record("C7", "缴纳罚款并恢复借阅资格", "fine 3 已缴；王强恢复正常",
           f"{msg}；罚款={f3['status']}；读者={r3}", passed)

    # ---------- D 查询统计 ----------
    overdue = services.overdue_list()
    overdue_by_no = {row["reader_no"]: row for row in overdue}
    due1 = one("SELECT due_date FROM borrow_record WHERE borrow_id=1")["due_date"]
    overdue_days1 = max((date.today() - due1).days, 0)
    expected_zhang_due = (Decimal(overdue_days1) * Decimal("0.10")).quantize(Decimal("0.01"))
    zhang_overdue = overdue_by_no.get("2026010101")
    ok = (zhang_overdue is not None and zhang_overdue["overdue_days"] == overdue_days1
          and Decimal(str(zhang_overdue["fine_amount"])) == expected_zhang_due)
    record("D1", "逾期借阅清单视图",
           f"包含张伟 2026010101：逾期 {overdue_days1} 天，{expected_zhang_due:.2f} 元",
           f"{len(overdue)} 条；张伟逾期={zhang_overdue['overdue_days'] if zhang_overdue else '-'} 天，"
           f"累计={zhang_overdue['fine_amount'] if zhang_overdue else '-'} 元", ok)

    rank = services.borrow_rank(10)
    desc = all(rank[i]["borrow_count"] >= rank[i + 1]["borrow_count"] for i in range(len(rank) - 1))
    record("D2", "借阅排行（TOP10）", "10 行且按借阅量降序", f"{len(rank)} 行；降序={desc}", len(rank) == 10 and desc)

    stat = services.borrow_stat()
    total = sum(int(r["borrow_count"]) for r in stat)
    record("D3", "分类与书目统计视图", "10 行，覆盖全部书目", f"{len(stat)} 行，累计借阅 {total} 次", len(stat) == 10)

    owed = services.owed_by_reader()
    by_no = {r["reader_no"]: r for r in owed}
    ok = ("2026010101" in by_no
          and Decimal(str(by_no["2026010101"]["total_due"])) == expected_zhang_due
          and "2026030101" in by_no
          and Decimal(str(by_no["2026030101"]["total_due"])) == Decimal("1.50"))
    record("D4", "欠费读者汇总", f"张伟 {expected_zhang_due:.2f}；赵磊 1.50",
           "；".join(f"{k} {v['total_due']}" for k, v in by_no.items()), ok)

    hist = services.borrow_history("2026010101")
    record("D5", "借阅历史查询", "张伟 2 条记录", f"{len(hist)} 条", len(hist) == 2)

    # ---------- F 批量数据加载 ----------
    csv_path = str(SCRIPT_DIR / "fixtures" / "books_mixed.csv")
    r = subprocess.run([sys.executable, str(C_DIR / "load_data.py"), "books", csv_path,
                        "--host", DB_CONFIG["host"], "--port", str(DB_CONFIG["port"]),
                        "--user", DB_CONFIG["user"], "--password", DB_CONFIG["password"],
                        "--database", DB_CONFIG["database"]],
                       capture_output=True, text=True, encoding="utf-8")
    good = one("SELECT COUNT(*) AS n FROM book WHERE isbn LIKE %s", ("97870000000%",))["n"]
    bad = one("SELECT COUNT(*) AS n FROM data_load_error")["n"]
    ok = r.returncode == 2 and good == 3 and bad == 3
    record("F1", "CSV 批量导入与错误行审计", "3 行入库、3 行失败、退出码 2",
           f"退出码 {r.returncode}；入库 {good} 行；错误表 {bad} 行", ok)

    passed = sum(1 for r in results if r["pass"])
    print("-" * 60)
    print(f"合计 {len(results)} 条，通过 {passed} 条，失败 {len(results) - passed} 条")

    with open(SCRIPT_DIR / "test_result.json", "w", encoding="utf-8") as fp:
        json.dump(results, fp, ensure_ascii=False, indent=2)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
