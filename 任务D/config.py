"""D 部分应用配置。演示环境把数据库参数集中放在这里，换机器只改本文件。"""

import os

DB_CONFIG = {
    "host": os.getenv("LIB_DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("LIB_DB_PORT", "3307")),
    "user": os.getenv("LIB_DB_USER", "library_app"),
    "password": os.getenv("LIB_DB_PASSWORD", "Lib@3307Campus"),
    "database": os.getenv("LIB_DB_NAME", "campus_library"),
}

SECRET_KEY = os.getenv("LIB_FLASK_SECRET", "campus-library-demo-key")

# 示例数据里 L002 是普通馆员，借还接口默认用这个工号留痕。
DEFAULT_LIBRARIAN_ID = os.getenv("LIB_DEFAULT_LIBRARIAN", "L002")
