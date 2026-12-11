import json
import time

from common import sqlBase


_TABLES_READY = False
MAX_AUDIT_ROWS = 5_000


@sqlBase.connect_sql
def ensure_tables(conn):
    global _TABLES_READY
    if _TABLES_READY:
        return
    conn.execute(
        "create table if not exists webhook_config("
        "singleton integer primary key check(singleton=1),"
        "enabled integer not null default 0,"
        "tokenSalt text default null,"
        "tokenHash text default null,"
        "reusableTokenSalt text default null,"
        "reusableTokenHash text default null,"
        "reusableTokenCiphertext text default null,"
        "reusableTokenCreatedAt integer default null,"
        "reusableTokenRotatedAt integer default null,"
        "allowedJobIds text not null default '[]',"
        "tokenCreatedAt integer default null,"
        "tokenRotatedAt integer default null,"
        "updatedAt integer not null)"
    )
    conn.execute(
        "insert or ignore into webhook_config(singleton, enabled, allowedJobIds, updatedAt) "
        "values(1, 0, '[]', ?)",
        (int(time.time()),),
    )
    columns = {row[1] for row in conn.execute("pragma table_info(webhook_config)").fetchall()}
    migrations = {
        "reusableTokenSalt": "text default null",
        "reusableTokenHash": "text default null",
        "reusableTokenCiphertext": "text default null",
        "reusableTokenCreatedAt": "integer default null",
        "reusableTokenRotatedAt": "integer default null",
    }
    for name, definition in migrations.items():
        if name not in columns:
            conn.execute(f"alter table webhook_config add column {name} {definition}")
    conn.execute(
        "create table if not exists webhook_audit("
        "id integer primary key autoincrement,"
        "requestId text, createdAt integer not null, jobId integer,"
        "outcome text not null, sourceHint text, detail text)"
    )
    conn.execute(
        "create index if not exists idx_webhook_audit_created_at "
        "on webhook_audit(createdAt desc)"
    )
    conn.commit()
    _TABLES_READY = True


def _decode_config(row):
    if not row:
        return {"enabled": 0, "allowedJobIds": []}
    try:
        allowed_job_ids = json.loads(row["allowedJobIds"] or "[]")
    except (TypeError, json.JSONDecodeError):
        row["enabled"] = 0
        allowed_job_ids = []
    row["allowedJobIds"] = allowed_job_ids if isinstance(allowed_job_ids, list) else []
    return row


def get_config():
    ensure_tables()
    rows = sqlBase.fetchall_to_table("select * from webhook_config where singleton=1")
    return _decode_config(rows[0] if rows else None)


def update_config(enabled, allowed_job_ids):
    ensure_tables()
    sqlBase.execute_update(
        "update webhook_config set enabled=?, allowedJobIds=?, updatedAt=? where singleton=1",
        (1 if enabled else 0, json.dumps(allowed_job_ids), int(time.time())),
    )
    return get_config()


def save_token_record(record, rotated=False):
    ensure_tables()
    now = int(time.time())
    sqlBase.execute_update(
        "update webhook_config set tokenSalt=?, tokenHash=?, tokenCreatedAt=?, tokenRotatedAt=?, updatedAt=? "
        "where singleton=1",
        (
            record["tokenSalt"],
            record["tokenHash"],
            now,
            now if rotated else None,
            now,
        ),
    )
    return get_config()


def save_reusable_token_record(record, rotated=False):
    ensure_tables()
    now = int(time.time())
    sqlBase.execute_update(
        "update webhook_config set reusableTokenSalt=?, reusableTokenHash=?, "
        "reusableTokenCiphertext=?, reusableTokenCreatedAt=?, reusableTokenRotatedAt=?, updatedAt=? "
        "where singleton=1",
        (
            record["reusableTokenSalt"],
            record["reusableTokenHash"],
            record["reusableTokenCiphertext"],
            now,
            now if rotated else None,
            now,
        ),
    )
    return get_config()


def revoke_legacy_token():
    ensure_tables()
    config = get_config()
    if not (config.get("reusableTokenSalt") and config.get("reusableTokenHash")
            and config.get("reusableTokenCiphertext")):
        raise ValueError("当前没有可保留的可重复查看 Token")
    sqlBase.execute_update(
        "update webhook_config set tokenSalt=null, tokenHash=null, updatedAt=? where singleton=1",
        (int(time.time()),),
    )
    return get_config()


def add_audit(request_id, job_id, outcome, source_hint=None, detail=None):
    ensure_tables()
    sqlBase.execute_insert(
        "insert into webhook_audit(requestId, createdAt, jobId, outcome, sourceHint, detail) "
        "values(?, ?, ?, ?, ?, ?)",
        (request_id, int(time.time()), job_id, outcome, source_hint, detail),
    )
    sqlBase.execute_update(
        "delete from webhook_audit where id not in "
        "(select id from webhook_audit order by id desc limit ?)",
        (MAX_AUDIT_ROWS,),
    )


def get_audit(limit=50):
    ensure_tables()
    return sqlBase.fetchall_to_table(
        "select id, requestId, createdAt, jobId, outcome, sourceHint, detail "
        "from webhook_audit order by id desc limit ?",
        (limit,),
    )
