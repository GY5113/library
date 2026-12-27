"""系统管理员手动导出 SQL，并从备份恢复业务数据库。"""

import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pymysql

from config import DB_CONFIG


BACKUP_DIR = Path(os.getenv(
    "LIB_DB_BACKUP_DIR",
    str(Path(os.getenv("LOCALAPPDATA", Path.home())) / "CampusLibrary" / "Backups"),
))
OPERATIONS_DIR = Path(__file__).resolve().parent.parent / "任务C" / "运维"
CHECK_SQL = OPERATIONS_DIR / "恢复核对.sql"
CATEGORY_LAB = "library_c_restore_lab"


class BackupError(RuntimeError):
    pass


def _database_name():
    name = DB_CONFIG["database"]
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,64}", name):
        raise BackupError("备份功能要求数据库名称仅包含字母、数字或下划线。")
    return name


def _backup_name(filename):
    return re.fullmatch(
        rf"{re.escape(_database_name())}_[0-9]{{8}}_[0-9]{{6}}_[0-9a-f]{{8}}\.sql", filename
    )


def list_backups():
    return sorted(
        (path.name for path in BACKUP_DIR.glob("*.sql")
         if _backup_name(path.name) and not path.is_symlink() and path.is_file()),
        reverse=True,
    )


def _client(name):
    found = shutil.which(name)
    if found:
        return found
    mysql_home = Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "MySQL"
    for candidate in sorted(mysql_home.glob(f"MySQL Server */bin/{name}.exe"), reverse=True):
        if candidate.is_file():
            return str(candidate)
    raise BackupError(f"未找到 {name}。请将 MySQL 的 bin 目录加入 PATH。")


def _credentials():
    return {
        "host": DB_CONFIG["host"],
        "port": DB_CONFIG["port"],
        "user": os.getenv("LIB_DB_MAINTENANCE_USER", DB_CONFIG["user"]),
        "password": os.getenv("LIB_DB_MAINTENANCE_PASSWORD", DB_CONFIG["password"]),
    }


def _option_value(value):
    value = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + value.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + '"'


@contextmanager
def _client_options(credentials):
    # MySQL 从临时配置文件读取密码，进程参数里只出现文件路径。
    with TemporaryDirectory(prefix="campus-library-mysql-") as directory:
        config = Path(directory) / "client.cnf"
        with config.open("x", encoding="utf-8") as file:
            if os.name != "nt":
                config.chmod(0o600)
            file.write("[client]\n")
            for key, value in credentials.items():
                file.write(f"{key}={_option_value(value)}\n")
        env = {**os.environ, "MYSQL_TEST_LOGIN_FILE": str(Path(directory) / "unused.mylogin.cnf")}
        yield f"--defaults-file={config}", env


def _run(client, options, args, *, stdin=None, stdout=None):
    defaults, env = options
    try:
        result = subprocess.run(
            [_client(client), defaults, "--default-character-set=utf8mb4", *args],
            stdin=stdin,
            stdout=stdout if stdout is not None else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=180,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"{client} 执行超时。") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise BackupError(f"{client} 执行失败：{detail[:240] or result.returncode}")


def create_backup():
    name = _database_name()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"{name}_{stamp}_{uuid4().hex[:8]}.sql"
    partial = path.with_suffix(".sql.partial")
    try:
        with _client_options(_credentials()) as defaults, partial.open("xb") as output:
            _run("mysqldump", defaults, [
                "--single-transaction", "--skip-lock-tables", "--no-tablespaces",
                "--set-gtid-purged=OFF", "--routines", "--events", "--triggers", "--", name,
            ], stdout=output)
        if not partial.stat().st_size:
            raise BackupError("备份文件为空。")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path.name


def export_and_restore_category():
    database = _database_name()
    if database.lower() == CATEGORY_LAB:
        raise BackupError("业务库和分类表恢复实验库必须使用不同的名称。")

    script = (OPERATIONS_DIR / "备份恢复.sql").read_text(encoding="utf-8")
    statements = {
        name: sql.replace("campus_library.category", f"`{database}`.`category`")
        for name, sql in re.findall(r"^-- @category-(\w+)\n([^;]+);", script, re.MULTILINE)
    }
    export_sql = re.sub(r"(INTO OUTFILE) '[^']*'", r"\1 %s", statements["export"], count=1)
    load_sql = re.sub(r"(LOAD DATA INFILE) '[^']*'", r"\1 %s", statements["load"], count=1)

    with (
        pymysql.connect(**_credentials(), charset="utf8mb4", autocommit=False) as conn,
        conn.cursor() as cursor,
    ):
        cursor.execute("SELECT @@GLOBAL.secure_file_priv, @@GLOBAL.datadir")
        allowed_directory, data_directory = cursor.fetchone()
        if allowed_directory is None:
            raise BackupError("MySQL 的 secure_file_priv 禁用了文件导入导出。")
        directory = (allowed_directory or data_directory).replace("\\", "/").rstrip("/")
        filename = f"library_category_{uuid4().hex}.tsv"
        path = f"{directory}/{filename}"

        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{CATEGORY_LAB}` "
                       "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cursor.execute(f"USE `{CATEGORY_LAB}`")
        cursor.execute(f"CREATE TABLE IF NOT EXISTS category LIKE `{database}`.category")
        cursor.execute(export_sql, (path,))
        cursor.execute("DELETE FROM category")
        loaded = cursor.execute(load_sql, (path,))
        if cursor.warning_count:
            raise BackupError("分类表恢复产生警告，已取消写入实验库。")
        cursor.execute(statements["verify"])
        if cursor.fetchone() != ("identical", None, None, None, "PASS"):
            raise BackupError("分类表恢复结果与源表不一致，已取消写入实验库。")
        conn.commit()
    return path, loaded


def _import_backup(path, options, database):
    with path.open("rb") as sql:
        _run("mysql", options, [
            "--binary-mode", "--local-infile=0", f"--database={database}",
        ], stdin=sql)


def _check_restore(cursor, database):
    cursor.execute(f"USE `{database}`")
    cursor.execute(CHECK_SQL.read_text(encoding="utf-8"))
    cursor.fetchone()


def _routine_grants(cursor, database):
    # DROP PROCEDURE / FUNCTION 同时清除 MySQL 上的例程权限。
    cursor.execute(
        "SELECT User, Host, Routine_name, Routine_type, Proc_priv "
        "FROM mysql.procs_priv WHERE Db = %s",
        (database,),
    )
    return cursor.fetchall()


def _restore_grants(cursor, database, grants):
    cursor.execute("SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA = %s",
                   (database,))
    routines = {(name.lower(), kind) for name, kind in cursor.fetchall()}
    for user, host, routine, kind, privileges in grants:
        if (routine.lower(), kind) not in routines:
            continue
        names = set(privileges.split(","))
        permissions = ", ".join(sorted({"Execute": "EXECUTE", "Alter Routine": "ALTER ROUTINE"}[p]
                                       for p in names if p in ("Execute", "Alter Routine")))
        if permissions:
            identifier = routine.replace("`", "``")
            grant_option = " WITH GRANT OPTION" if "Grant" in names else ""
            cursor.execute(
                f"GRANT {permissions} ON {kind} `{database}`.`{identifier}` TO %s@%s{grant_option}",
                (user, host),
            )


def restore_backup(filename):
    if not _backup_name(filename):
        raise BackupError("请选择此页面列出的备份。")
    path = BACKUP_DIR / filename
    if path.is_symlink() or not path.is_file():
        raise BackupError("备份文件不存在。")

    database = _database_name()
    trial = f"{database[:32]}_restore_{uuid4().hex[:12]}"
    credentials = _credentials()
    with (
        pymysql.connect(**credentials, charset="utf8mb4", autocommit=True) as conn,
        conn.cursor() as cursor,
        _client_options(credentials) as options,
    ):
        grants = _routine_grants(cursor, database)
        # mysqldump 使用单库模式，不带 --databases，恢复时由客户端选择目标库。
        cursor.execute(f"CREATE DATABASE `{trial}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        try:
            _import_backup(path, options, trial)
            _check_restore(cursor, trial)
        finally:
            cursor.execute(f"DROP DATABASE `{trial}`")

        pre_restore = create_backup()
        try:
            _import_backup(path, options, database)
            _check_restore(cursor, database)
            _restore_grants(cursor, database, grants)
        except Exception as error:
            try:
                _import_backup(BACKUP_DIR / pre_restore, options, database)
                _check_restore(cursor, database)
                _restore_grants(cursor, database, grants)
            except Exception as fallback_error:
                raise BackupError(f"恢复失败，请核对当前库并从 {pre_restore} 手动恢复。") from fallback_error
            raise BackupError(f"恢复失败，已用 {pre_restore} 恢复到操作前的状态。") from error
    return pre_restore
