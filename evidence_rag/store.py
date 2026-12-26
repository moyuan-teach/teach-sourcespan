"""SQLite transactions: snapshot reads, atomic batches and append-only revisions."""
from contextlib import contextmanager
from pathlib import Path
import json
import secrets
import sqlite3

from .contracts import Actor, Problem, digest, name

# Apply grants to the current version before loading text, terms or vectors.
VISIBLE = """
 FROM heads h JOIN versions v USING (tenant,key,version)
 WHERE v.tenant=:tenant AND v.operation!='delete'
 AND (:admin OR EXISTS (
    SELECT 1 FROM grants g WHERE g.tenant=v.tenant AND g.key=v.key
    AND g.version=v.version AND g.reader IN ('*',:name)
 ))
"""
META = """v.key,v.title,v.version,v.collection,v.operation,v.created,v.restored_from,
 length(v.text) AS characters,(SELECT count(*) FROM chunks c WHERE
 (c.tenant,c.key,c.version)=(v.tenant,v.key,v.version)) AS chunks"""


def scope(user):
    return {"tenant": user.tenant, "name": user.name, "admin": user.role == "admin"}


def revision(db, user):
    return db.execute("SELECT revision FROM tenants WHERE tenant=?", (user.tenant,)).fetchone()[0]


def live(db, user):
    if not db.execute("SELECT 1 FROM accounts WHERE tenant=? AND name=? AND token_hash=? AND role=?",
                      (user.tenant, user.name, user.token_hash, user.role)).fetchone():
        raise Problem("登录凭据已失效。", 401)


def readers(db, tenant, key, version):
    return [r[0] for r in db.execute(
        "SELECT reader FROM grants WHERE tenant=? AND key=? AND version=? ORDER BY reader",
        (tenant, key, version))]


class Store:
    def __init__(self, path, *, initialize=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if (app_id, version) == (0x45524147, 1):
                return
            if not initialize or app_id or version or db.execute("SELECT 1 FROM sqlite_master").fetchone():
                raise Problem("请选择空文件或兼容版本的 Evidence RAG 数据库。")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self, user=None, *, write=False):
        with self.connect() as db:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if user:
                    live(db, user)
                yield db

    def issue(self, tenant, account, role, rotate=False):
        name(tenant)
        name(account)
        if role not in ("admin", "reader"):
            raise Problem("无效角色。")
        token = secrets.token_urlsafe(32)
        with self.transaction(write=True) as db:
            db.execute("INSERT OR IGNORE INTO tenants(tenant) VALUES (?)", (tenant,))
            if not rotate and db.execute("SELECT 1 FROM accounts WHERE tenant=? AND name=?",
                                         (tenant, account)).fetchone():
                raise Problem("账号已存在。确认要废止旧令牌时请使用 --rotate。", 409)
            db.execute("""INSERT INTO accounts VALUES (?,?,?,?)
                       ON CONFLICT(tenant,name) DO UPDATE SET
                       role=excluded.role,token_hash=excluded.token_hash""",
                       (tenant, account, role, digest(token)))
        return token

    def authenticate(self, token):
        with self.connect() as db:
            row = db.execute("SELECT * FROM accounts WHERE token_hash=?", (digest(token),)).fetchone()
        if not row:
            raise Problem("请使用有效的访问令牌。", 401)
        return Actor(**dict(row))

    def listing(self, user):
        with self.transaction(user) as db:
            rows = db.execute("SELECT " + META + VISIBLE + " ORDER BY v.created DESC,v.key", scope(user))
            return [dict(row) for row in rows]

    def document(self, user, key, version=None):
        args = dict(scope(user), key=name(key))
        cond = VISIBLE + " AND v.key=:key"
        if version is not None:
            user.require_admin()
            args["version"] = version
            cond = " FROM versions v WHERE tenant=:tenant AND key=:key AND version=:version"
        with self.transaction(user) as db:
            row = db.execute("SELECT " + META + ",v.text,v.digest" + cond, args).fetchone()
            if not row or row["operation"] == "delete":
                raise Problem("文档不存在或无权读取。", 404)
            doc = dict(row)
            params = (user.tenant, key, doc["version"])
            if user.role == "admin":
                doc["readers"] = readers(db, *params)
            doc["segments"] = [dict(c) for c in db.execute(
                """SELECT ordinal,start,end,heading FROM chunks WHERE tenant=? AND key=?
                AND version=? ORDER BY ordinal""", params)]
            return doc

    def history(self, user):
        user.require_admin()
        with self.transaction(user) as db:
            rows = db.execute("SELECT " + META + """,v.author, v.version=h.version AS current
                FROM versions v JOIN heads h USING(tenant,key) WHERE v.tenant=?
                ORDER BY v.rowid DESC LIMIT 250""", (user.tenant,))
            return [dict(row) for row in rows]

    def snapshot(self, user, collection):
        args = dict(scope(user), collection=collection)
        sql = """WITH visible AS (SELECT v.tenant,v.key,v.version,v.title,v.text,v.collection""" + VISIBLE + """
            AND (:collection IS NULL OR v.collection=:collection))
            SELECT v.key,v.version,v.title,v.collection,c.ordinal,c.start,c.end,c.heading,
               substr(v.text,c.start+1,c.end-c.start) AS quote,c.terms,c.model,c.vector
            FROM visible v JOIN chunks c USING(tenant,key,version)
            ORDER BY v.key,c.ordinal LIMIT 10001"""
        with self.transaction(user) as db:
            rows, budget = [], 32_000_000
            for row in db.execute(sql, args):
                budget -= len(row["terms"].encode()) + len(row["vector"].encode())
                if budget < 0 or len(rows) >= 10_000:
                    raise Problem("候选索引超过 32 MB 或 10000 个分块，请限定集合。", 413)
                rows.append(dict(row))
            return revision(db, user), rows

    @staticmethod
    def current(db, user, key, expected):
        row = db.execute("""SELECT v.* FROM heads JOIN versions v USING(tenant,key,version)
                         WHERE v.tenant=? AND v.key=?""", (user.tenant, key)).fetchone()
        if (row["version"] if row else 0) != expected:
            raise Problem("文档版本已变化，请刷新后重试。", 409)
        return row

    @staticmethod
    def _append(db, user, doc, chunks, operation, source=None):
        current = Store.current(db, user, doc.key, doc.expected)
        if current and current["operation"] == "delete" and operation != "restore":
            raise Problem("请从历史记录恢复已删除的文档。", 409)
        fingerprint = doc.fingerprint()
        if operation == "publish" and current and current["digest"] == fingerprint:
            return {"key": doc.key, "version": doc.expected, "operation": "unchanged"}
        version = doc.expected + 1
        pk = (user.tenant, doc.key, version)
        db.execute("""INSERT INTO versions
            (tenant,key,version,collection,title,text,digest,author,operation,restored_from)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (*pk, doc.collection, doc.title, doc.text, fingerprint, user.name, operation, source))
        db.executemany("INSERT INTO grants VALUES (?,?,?,?)", [(*pk, r) for r in doc.readers])
        db.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (*pk, i, c["start"], c["end"], c["heading"], json.dumps(c["terms"], ensure_ascii=False),
             json.dumps(c["vector"]), c["model"]) for i, c in enumerate(chunks)])
        db.execute("""INSERT INTO heads VALUES (?,?,?) ON CONFLICT(tenant,key)
                   DO UPDATE SET version=excluded.version""", pk)
        db.execute("UPDATE tenants SET revision=revision+1 WHERE tenant=?", (user.tenant,))
        return {"key": doc.key, "version": version, "operation": operation, "chunks": len(chunks)}

    def publish(self, user, batch, source=None):
        user.require_admin()
        with self.transaction(user, write=True) as db:
            return [self._append(db, user, doc, chunks, "restore" if source else "publish", source)
                    for doc, chunks in batch]

    def delete(self, user, key, expected):
        from .contracts import Document
        user.require_admin()
        with self.transaction(user, write=True) as db:
            row = self.current(db, user, name(key), expected)
            if not row or row["operation"] == "delete":
                raise Problem("文档不存在。", 404)
            doc = Document(key, row["title"], "", row["collection"],
                           tuple(readers(db, user.tenant, key, expected)), expected)
            return self._append(db, user, doc, [], "delete")

    def remember(self, user, rev, trace):
        # No model I/O while holding a writer lock. Discard stale results if ACLs
        # or the corpus changed during ranking or generation.
        with self.transaction(user, write=True) as db:
            if revision(db, user) != rev:
                raise Problem("检索期间知识库已更新，请重新提问。", 409)
            db.execute("""INSERT INTO traces (id,tenant,name,status,mode,ms,hits)
                       VALUES (?,?,?,?,?,?,?)""", (trace["id"], user.tenant, user.name,
                       trace["status"], trace["mode"], trace["ms"], trace["hits"]))
            db.execute("""DELETE FROM traces WHERE rowid IN (SELECT rowid FROM traces
                       WHERE tenant=? AND name=? ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET 200)""",
                       (user.tenant, user.name))

    def traces(self, user):
        with self.transaction(user) as db:
            return [dict(row) for row in db.execute("""SELECT id,status,mode,ms,hits,created FROM traces
                WHERE tenant=? AND name=? ORDER BY created DESC,rowid DESC LIMIT 30""",
                (user.tenant, user.name))]
