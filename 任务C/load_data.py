#!/usr/bin/env python3
"""按行导入书目或读者 CSV，保留批次汇总和失败明细。"""

from __future__ import annotations

import argparse
import csv
import getpass
import json
import sys
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

try:
    import pymysql
    from pymysql.err import MySQLError
except ImportError as exc:
    raise SystemExit(
        "缺少 PyMySQL，请先运行：python -m pip install PyMySQL"
    ) from exc


TABLE_COLUMNS = {
    "books": (
        "book",
        ("isbn", "title", "author", "publisher", "publish_year", "price", "category_id"),
        ("isbn", "title", "author", "publisher", "publish_year", "price", "category_id"),
    ),
    "readers": (
        "reader",
        ("reader_no", "name", "gender", "phone", "reg_date", "status", "type_id"),
        ("reader_no", "name", "gender", "phone", "reg_date", "status", "type_id"),
    ),
}


def clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value if value else None


def validate_row(kind: str, row: dict[str, str | None]) -> None:
    if kind == "books":
        for field in ("isbn", "title", "category_id"):
            if not row.get(field):
                raise ValueError(f"必填字段 {field} 不能为空")
        if row.get("publish_year"):
            year = int(row["publish_year"])
            if not 1901 <= year <= 2155:
                raise ValueError("publish_year 必须在 MySQL YEAR 支持的 1901 至 2155 范围内")
        if row.get("price"):
            price = Decimal(row["price"])
            if price < 0:
                raise ValueError("price 不能小于 0")
    else:
        for field in ("reader_no", "name", "type_id"):
            if not row.get(field):
                raise ValueError(f"必填字段 {field} 不能为空")
        int(row["type_id"])
        if row.get("gender") and row["gender"] not in {"M", "F"}:
            raise ValueError("gender 只接受 M、F 或空值")
        if row.get("status") and row["status"] not in {"正常", "停借", "注销"}:
            raise ValueError("status 只接受 正常、停借、注销")
        if row.get("reg_date"):
            date.fromisoformat(row["reg_date"])


def parse_value(kind: str, column: str, value: str | None):
    if value is None:
        return None
    if column in {"publish_year", "type_id"}:
        return int(value)
    if column == "price":
        return Decimal(value).quantize(Decimal("0.01"))
    if column == "reg_date":
        return date.fromisoformat(value)
    return value


def main() -> int:
    parser = argparse.ArgumentParser(
        description="批量导入书目或读者 CSV，逐行记录校验和数据库错误。"
    )
    parser.add_argument("kind", choices=TABLE_COLUMNS, help="导入类型")
    parser.add_argument("csv_file", type=Path, help="UTF-8 CSV 文件")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3306)
    parser.add_argument("--user", default="library_csv")
    parser.add_argument("--password", help="省略时安全提示输入")
    parser.add_argument("--database", default="campus_library")
    args = parser.parse_args()

    if not args.csv_file.is_file():
        parser.error(f"CSV 文件不存在：{args.csv_file}")
    password = args.password if args.password is not None else getpass.getpass("MySQL 密码：")
    table, required_headers, columns = TABLE_COLUMNS[args.kind]
    placeholders = ", ".join(["%s"] * len(columns))
    column_sql = ", ".join(f"`{column}`" for column in columns)
    insert_sql = f"INSERT INTO `{table}` ({column_sql}) VALUES ({placeholders})"
    run_id = str(uuid.uuid4())
    success_count = 0
    source_file = str(args.csv_file.resolve())

    connection = pymysql.connect(
        host=args.host,
        port=args.port,
        user=args.user,
        password=password,
        database=args.database,
        charset="utf8mb4",
        autocommit=False,
    )
    try:
        with args.csv_file.open("r", encoding="utf-8-sig", newline="") as csv_stream:
            reader = csv.DictReader(csv_stream)
            headers = reader.fieldnames or []
            missing_headers = sorted(set(required_headers) - set(headers))
            if missing_headers:
                raise ValueError(f"CSV 缺少表头：{', '.join(missing_headers)}")

            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO data_load_batch (run_id, source_file, target_table, success_count)
                       VALUES (%s, %s, %s, 0)""",
                    (run_id, source_file, table),
                )
                for raw_row in reader:
                    line_number = reader.line_num
                    row = {key: clean_value(value) for key, value in raw_row.items() if key is not None}
                    if args.kind == "readers" and not row.get("status"):
                        row["status"] = "正常"
                    cursor.execute("SAVEPOINT load_row")
                    try:
                        validate_row(args.kind, row)
                        values = tuple(parse_value(args.kind, column, row.get(column)) for column in columns)
                        cursor.execute(insert_sql, values)
                        cursor.execute("RELEASE SAVEPOINT load_row")
                        success_count += 1
                    except (ValueError, InvalidOperation, MySQLError) as exc:
                        cursor.execute("ROLLBACK TO SAVEPOINT load_row")
                        cursor.execute("RELEASE SAVEPOINT load_row")
                        cursor.execute(
                            """INSERT INTO data_load_error
                               (run_id, source_file, line_number, target_table, error_message, raw_row)
                               VALUES (%s, %s, %s, %s, %s, %s)""",
                            (
                                run_id,
                                source_file,
                                line_number,
                                table,
                                str(exc)[:1000],
                                json.dumps(raw_row, ensure_ascii=False, default=str),
                            ),
                        )
                cursor.execute(
                    """UPDATE data_load_batch SET success_count = %s
                       WHERE run_id = %s""",
                    (success_count, run_id),
                )
                cursor.execute("SELECT error_count FROM data_load_batch WHERE run_id = %s", (run_id,))
                (error_count,) = cursor.fetchone()
                connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print(f"导入完成，成功 {success_count} 行，失败 {error_count} 行，批次号 {run_id}")
    print(f"批次汇总与失败明细可在 {args.database} 的 data_load_batch 和 data_load_error 查询")
    return 0 if error_count == 0 else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, MySQLError) as exc:
        print(f"导入中止：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
