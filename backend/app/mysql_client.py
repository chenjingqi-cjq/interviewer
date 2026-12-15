"""MySQL 连接层：把 pymysql 包装成应用一直在用的那套接口。

业务代码里的 SQL 仍是 `?` 占位符、`row["col"]`、`row[0]`、`cursor.lastrowid`
这种写法，方言差异（`?`→`%s`、行格式、影响行数口径）全部在这层出口处抹平，
避免为了换数据库把 1.5 万行业务 SQL 重写一遍。
"""

from __future__ import annotations

import re
import threading
import time

import pymysql
from pymysql.constants import CLIENT
from pymysql.err import (  # noqa: F401  供业务代码按 db 层捕获异常
    DatabaseError,
    IntegrityError,
    MySQLError,
    OperationalError,
    ProgrammingError,
)

from .config import get_env, load_env
from .services import perf

DEFAULTS = {
    "host": "127.0.0.1",
    "port": "3306",
    "user": "teae",
    "database": "teae",
}


def mysql_config() -> dict:
    """读取 MySQL 连接参数；口令缺失时直接报错，不静默回退到别的库。"""
    load_env()
    password = get_env("MYSQL_PASSWORD")
    if not password:
        raise RuntimeError(
            "缺少 MYSQL_PASSWORD：请在 backend/.env 配置 MySQL 连接参数"
            "（MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DATABASE）"
        )
    return {
        "host": get_env("MYSQL_HOST", DEFAULTS["host"]),
        "port": int(get_env("MYSQL_PORT", DEFAULTS["port"])),
        "user": get_env("MYSQL_USER", DEFAULTS["user"]),
        "password": password,
        "database": get_env("MYSQL_DATABASE", DEFAULTS["database"]),
    }


class Row(dict):
    """sqlite3.Row 的替身：列名与位置两种取法都支持。

    业务代码里既有 `row["id"]`，也有 `fetchone()[0]` 这种取单列计数值的写法，
    纯 dict 满足不了后者，所以额外保存一份按列序排列的值。
    """

    __slots__ = ("_values",)

    def __init__(self, columns: list[str], values: tuple):
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        return dict.__getitem__(self, key)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return "Row(%s)" % ", ".join("%s=%r" % item for item in self.items())


def translate(sql: str) -> str:
    """把 SQLite 的 `?` 占位符换成 pymysql 的 `%s`。

    所有 `%` 都要写成 `%%`——包括字符串字面量里的（如 `LIKE '%x%'`、
    `DATE_FORMAT(..., '%Y-%m-%d')`）：pymysql 是先转义参数、再对整条 SQL 做
    `%` 格式化，漏掉一处就会把 `%Y` 当成格式符报错。
    """
    # SQLite → MySQL 方言重写：放在 ?→%s 转义之前，列名不会被误判成占位符。
    #   ON CONFLICT(col) DO UPDATE SET  →  ON DUPLICATE KEY UPDATE
    #   excluded.col                    →  VALUES(col)
    # 仅在无引号字面量/注释命中的前提下安全；当前代码库中 excluded. 只出现在
    # 上述三处 UPSERT 语句里，不会误伤字符串字面量。
    sql = re.sub(
        r"ON CONFLICT\s*\([^)]*\)\s*DO UPDATE SET",
        "ON DUPLICATE KEY UPDATE",
        sql,
        flags=re.IGNORECASE,
    )
    sql = re.sub(
        r"\bexcluded\.([A-Za-z_][A-Za-z0-9_]*)",
        r"VALUES(\1)",
        sql,
        flags=re.IGNORECASE,
    )
    out = []
    i = 0
    quote = ""
    length = len(sql)
    while i < length:
        ch = sql[i]
        if quote:
            if ch == quote:
                if i + 1 < length and sql[i + 1] == quote:  # '' 转义
                    out.append(ch)
                    out.append(sql[i + 1])
                    i += 2
                    continue
                quote = ""
            out.append("%%" if ch == "%" else ch)
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "-" and sql[i : i + 2] == "--":
            end = sql.find("\n", i)
            end = length if end == -1 else end
            out.append(sql[i:end])
            i = end
            continue
        if ch == "#":
            end = sql.find("\n", i)
            end = length if end == -1 else end
            out.append(sql[i:end])
            i = end
            continue
        if ch == "/" and sql[i : i + 2] == "/*":
            end = sql.find("*/", i)
            end = length if end == -1 else end + 2
            out.append(sql[i:end])
            i = end
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        if ch == "%":
            out.append("%%")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_script(sql: str) -> list[str]:
    """按分号切脚本，忽略字符串与注释里的分号。"""
    statements = []
    buf = []
    i = 0
    quote = ""
    length = len(sql)
    while i < length:
        ch = sql[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                if i + 1 < length and sql[i + 1] == quote:
                    buf.append(sql[i + 1])
                    i += 2
                    continue
                quote = ""
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "-" and sql[i : i + 2] == "--":
            end = sql.find("\n", i)
            end = length if end == -1 else end
            i = end
            continue
        if ch == ";":
            statements.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return [stmt for stmt in (part.strip() for part in statements) if stmt]


class Cursor:
    """包一层 pymysql cursor，返回 Row 而不是元组。"""

    def __init__(self, cursor):
        self._cursor = cursor
        self._columns = [d[0] for d in (cursor.description or [])]

    @property
    def description(self):
        return self._cursor.description

    @property
    def columns(self) -> list[str]:
        return self._columns

    @property
    def lastrowid(self) -> int:
        return self._cursor.lastrowid or 0

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def _row(self, values):
        return None if values is None else Row(self._columns, values)

    def fetchone(self):
        return self._row(self._cursor.fetchone())

    def fetchall(self):
        return [self._row(values) for values in self._cursor.fetchall()]

    def fetchall_raw(self):
        return self._cursor.fetchall()

    def __iter__(self):
        # sqlite3.Cursor 本身可迭代，应用里有 `for row in conn.execute(...)` 的写法；
        # pymysql 默认客户端缓冲，先取全再遍历是安全的。
        return iter(self.fetchall())

    def close(self):
        self._cursor.close()


class Connection:
    """与 sqlite3.Connection 同名的接口：execute / executescript / commit / rollback / close。"""

    def __init__(self, raw, pooled: bool = True):
        self._raw = raw
        self._pooled = pooled
        self._closed = False

    def execute(self, sql: str, params=()):
        cursor = self._raw.cursor()
        if params is None:
            params = ()
        started = time.perf_counter()
        try:
            cursor.execute(translate(sql), params if isinstance(params, tuple) else tuple(params))
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            if elapsed >= 300:
                perf.record_sql(sql, elapsed)
        return Cursor(cursor)

    def executemany(self, sql: str, seq):
        cursor = self._raw.cursor()
        cursor.executemany(translate(sql), [tuple(item) for item in seq])
        return Cursor(cursor)

    def executescript(self, sql: str) -> None:
        for statement in split_script(sql):
            self._raw.cursor().execute(statement)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        """归还连接而不是真的断开：连接池里可以复用到下一个请求。"""
        if self._closed:
            return
        self._closed = True
        raw = self._raw
        self._raw = None
        if raw is None:
            return
        if self._pooled:
            _release_raw(raw)
        else:
            raw.close()

    @property
    def raw(self):
        return self._raw


# 空闲连接池：握手 + 4 条 SET 大约 30-50ms，占 /api/health 这类轻接口的绝大部分耗时。
# 池子只缓存已经初始化好的 raw 连接，取用时 ping 一次剔除被 MySQL 断掉的空闲连接。
_POOL_LOCK = threading.Lock()
_POOL: list = []


def _pool_size() -> int:
    try:
        return max(1, min(32, int(get_env("MYSQL_POOL_SIZE", "8"))))
    except (TypeError, ValueError):
        return 8


def _new_raw():
    """真正建连并完成会话级设置；只有池空时才走这里。"""
    config = mysql_config()
    raw = pymysql.connect(
        **config,
        charset="utf8mb4",
        autocommit=False,
        # SQLite 的 UPDATE rowcount 按「匹配到的行」计，MySQL 默认按「真正改动的行」计，
        # 应用用 rowcount 判断记录是否存在，少了这个标志会把命中当成 0 行。
        client_flag=CLIENT.FOUND_ROWS,
        connect_timeout=10,
        read_timeout=120,
        write_timeout=120,
        sql_mode="ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,"
                 "NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION",
    )
    session = raw.cursor()
    # 默认 REPEATABLE READ 会让同一会话内的重复读拿到旧快照，调度器的 CAS 抢占依赖读到最新值。
    session.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    # 应用写入的是本地时间字符串，训练到期判定却用 CURDATE()；会话时区统一到 +08:00，
    # 避免容器/MySQL 默认 UTC 时在 00:00-08:00 区间把当天任务判成未到期。
    session.execute("SET SESSION time_zone = '+08:00'")
    # 对应原 SQLite 的 busy_timeout：锁等待 30 秒后报错，而不是长时间挂住请求。
    session.execute("SET SESSION innodb_lock_wait_timeout = 30")
    session.close()
    return raw


def _acquire_raw():
    with _POOL_LOCK:
        while _POOL:
            raw = _POOL.pop()
            try:
                raw.ping(reconnect=False)
                return raw
            except Exception:
                try:
                    raw.close()
                except Exception:
                    pass
    return _new_raw()


def _release_raw(raw) -> None:
    """回滚未提交的事务后放回池子；池满或回滚失败则真正关闭。"""
    try:
        raw.rollback()
    except Exception:
        try:
            raw.close()
        except Exception:
            pass
        return
    with _POOL_LOCK:
        if len(_POOL) < _pool_size():
            _POOL.append(raw)
            return
    try:
        raw.close()
    except Exception:
        pass


def connect() -> Connection:
    """取一条可用会话：优先复用池内连接，池空时才重新握手。"""
    return Connection(_acquire_raw())


def database_size_bytes() -> int:
    """information_schema 里当前库占用（数据 + 索引），用于后台的容量展示。"""
    config = mysql_config()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT SUM(DATA_LENGTH + INDEX_LENGTH) FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = ?",
            (config["database"],),
        ).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
    finally:
        conn.close()


def table_names() -> list[str]:
    conn = connect()
    try:
        return [
            row[0]
            for row in conn.execute(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME"
            ).fetchall()
        ]
    finally:
        conn.close()


_TABLES_CACHE: dict[str, set[str]] = {}


def table_columns(table: str) -> set[str]:
    """列名集合：替代原 SQLite 的 PRAGMA table_info。"""
    cached = _TABLES_CACHE.get(table)
    if cached is not None:
        return cached
    conn = connect()
    try:
        columns = {
            row[0]
            for row in conn.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?",
                (table,),
            ).fetchall()
        }
    finally:
        conn.close()
    _TABLES_CACHE[table] = columns
    return columns


def quote_ident(name: str) -> str:
    """反引号包裹标识符，同时挡掉非法字符。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        raise ValueError(f"非法标识符: {name!r}")
    return "`%s`" % name
