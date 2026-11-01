"""The SQLAlchemy Core engine used by reports (decision D5).

Reports read the database with hand-written SQL through SQLAlchemy Core; Django migrations still
own the whole schema and SQLAlchemy never creates or changes anything.

Read-only is enforced by PostgreSQL, not just by convention: every connection the engine opens
is switched to read-only transactions, so an INSERT, UPDATE or DELETE sent through it fails with
"cannot execute ... in a read-only transaction". (A separate PostgreSQL user with only SELECT
rights would be stronger still; see the README for production.)

The connection details come from Django's own database settings, so there is one source of
truth, and tests automatically use the test database.
"""

import threading

from django.db import connections
from sqlalchemy import URL, Engine, create_engine, event

# One engine (and connection pool) per set of connection details, created on first use.
_engines: dict[tuple, Engine] = {}
_lock = threading.Lock()


def get_engine() -> Engine:
    """The read-only SQLAlchemy engine for the reporting queries, one per database (cached)."""
    settings = connections["default"].settings_dict
    key = (
        settings["HOST"],
        settings["PORT"],
        settings["NAME"],
        settings["USER"],
        settings["PASSWORD"],
    )
    with _lock:
        if key not in _engines:
            _engines[key] = _create_engine(*key)
        return _engines[key]


def _create_engine(host, port, name, user, password) -> Engine:
    url = URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        host=host,
        port=int(port) if port else None,
        database=name,
    )
    engine = create_engine(
        url,
        pool_size=2,  # reports are occasional staff requests, not traffic
        max_overflow=2,
        pool_pre_ping=True,  # replace connections the server closed (restart, idle timeout)
    )
    event.listen(engine, "connect", _make_read_only)
    return engine


def _make_read_only(dbapi_connection, connection_record) -> None:
    # Applies to every later transaction on this connection. Run in autocommit so the SET is
    # not itself inside a transaction that would stay read-write.
    autocommit = dbapi_connection.autocommit
    dbapi_connection.autocommit = True
    with dbapi_connection.cursor() as cursor:
        cursor.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    dbapi_connection.autocommit = autocommit


def dispose_engines() -> None:
    """Close every pooled connection (tests do this before the test database is dropped)."""
    with _lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
