"""按 B 的脚本重建示例库，并导入 C 的 advanced.sql。会 DROP campus_library，演示前用。"""

import shutil
import subprocess
from pathlib import Path

import pymysql
from pymysql.constants import CLIENT

import db
from config import DB_CONFIG

BASE = Path(__file__).parent.parent
SCHEMA = BASE / "任务B" / "schema.sql"
SAMPLE = BASE / "任务B" / "sample_data.sql"
ADVANCED = BASE / "任务C" / "advanced.sql"


def _mysql_client():
    found = shutil.which("mysql")
    if found:
        return found
    for candidate in Path(r"C:\Program Files\MySQL").glob("MySQL Server */bin/mysql.exe"):
        if candidate.exists():
            return str(candidate)
    raise RuntimeError("未找到 mysql 客户端，请把 MySQL 的 bin 目录加入 PATH")


def _import_advanced():
    with ADVANCED.open("rb") as sql_file:
        result = subprocess.run(
            [
                _mysql_client(),
                "-h", DB_CONFIG["host"],
                "-P", str(DB_CONFIG["port"]),
                "-u", DB_CONFIG["user"],
                f"-p{DB_CONFIG['password']}",
                "--default-character-set=utf8mb4",
                DB_CONFIG["database"],
            ],
            stdin=sql_file,
            capture_output=True,
        )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))


def main():
    conn = pymysql.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        charset="utf8mb4",
        client_flag=CLIENT.MULTI_STATEMENTS,
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA.read_text(encoding="utf-8"))
            cur.execute(SAMPLE.read_text(encoding="utf-8"))
    finally:
        conn.close()
    _import_advanced()
    created, skipped = db.bootstrap_if_needed()
    print("已重建 campus_library，导入示例数据并加载 C 的 advanced.sql")
    print("补建对象：", created or "无")
    print("已有对象：", skipped or "无")


if __name__ == "__main__":
    main()
