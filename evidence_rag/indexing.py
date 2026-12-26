"""Versioned SQLite posting lists for the active document heads.

Posting keys cover every feature that can pass the local scoring gate. Dense
external embeddings have no such lexical guarantee and must use a bounded scan.
"""
import json

from .contracts import Problem
from .retrieval import local_vector, tokens


def features(terms, vector):
    # Single Chinese characters contribute to a score but cannot be the anchor.
    anchors = {term for term in terms if len(term) >= 2 or term.isascii()}
    if isinstance(vector, dict):
        anchors.update(vector)  # includes title terms and local semantic aliases
    return anchors


def lookup(question, mode, provider, strategy):
    if strategy == "scan":
        return "scan", None
    if mode != "keyword" and provider.embedding:
        return "dense_scan", None
    vector = local_vector(question) if mode != "keyword" else {}
    return "postings", features(tokens(question), vector)


def _add(db, pk, ordinal, terms, vector):
    db.executemany("INSERT INTO postings VALUES (?,?,?,?,?)", (
        (pk[0], term, pk[1], pk[2], ordinal)
        for term in sorted(features(terms, vector))))


def replace(db, pk, collection, chunks):
    # The old chunks stay addressable as immutable history. Only heads have
    # postings, so repeated edits never inflate the working search index.
    db.execute("DELETE FROM postings WHERE tenant=? AND key=?", pk[:2])
    db.execute("DELETE FROM catalog WHERE tenant=? AND key=?", pk[:2])
    if chunks:
        db.execute("INSERT INTO catalog VALUES (?,?,?,?,?)", (*pk, collection, len(chunks)))
        for ordinal, chunk in enumerate(chunks):
            _add(db, pk, ordinal, chunk["terms"], chunk["vector"])


def upgrade(db):
    """Upgrade a v1 database without touching document contents or calling a model."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 2:
            return  # another process migrated it while we waited for the lock
        db.execute("""CREATE TABLE catalog (
            tenant TEXT NOT NULL, key TEXT NOT NULL, version INTEGER NOT NULL,
            collection TEXT NOT NULL, chunk_count INTEGER NOT NULL,
            PRIMARY KEY (tenant,key),
            FOREIGN KEY (tenant,key,version) REFERENCES versions
        ) WITHOUT ROWID""")
        db.execute("""CREATE TABLE postings (
            tenant TEXT NOT NULL, term TEXT NOT NULL, key TEXT NOT NULL,
            version INTEGER NOT NULL, ordinal INTEGER NOT NULL,
            PRIMARY KEY (tenant,term,key,version,ordinal),
            FOREIGN KEY (tenant,key,version,ordinal) REFERENCES chunks
        ) WITHOUT ROWID""")
        db.execute("CREATE INDEX postings_by_doc ON postings(tenant,key)")
        db.execute("""INSERT INTO catalog
            SELECT v.tenant,v.key,v.version,v.collection,count(*)
            FROM heads h JOIN versions v USING(tenant,key,version)
            JOIN chunks c USING(tenant,key,version) WHERE v.operation!='delete'
            GROUP BY v.tenant,v.key,v.version,v.collection""")
        rows = db.execute("""SELECT c.tenant,c.key,c.version,c.ordinal,c.terms,c.vector
            FROM catalog v JOIN chunks c USING(tenant,key,version)""")
        for tenant, key, version, ordinal, terms, vector in rows:
            _add(db, (tenant, key, version), ordinal, json.loads(terms),
                 json.loads(vector) if vector.startswith("{") else None)
        db.execute("PRAGMA user_version = 2")


def candidates(db, args, terms, acl):
    """Intersect postings with live, authorized versions before loading payloads."""
    catalog = " FROM catalog v JOIN heads h USING(tenant,key,version)"
    visible = " WHERE v.tenant=:tenant AND (:collection IS NULL OR v.collection=:collection)" + acl
    total = db.execute("SELECT coalesce(sum(v.chunk_count),0)" + catalog + visible, args).fetchone()[0]
    if not total or (terms is not None and not terms):
        return total, []
    if terms is None:
        selected = ("SELECT v.tenant,v.key,v.version,c.ordinal" + catalog +
                    " JOIN chunks c USING(tenant,key,version)" + visible)
    else:
        params = {"term" + str(i): t for i, t in enumerate(sorted(terms))}
        args.update(params)
        # CROSS JOIN pins the indexed term lookup ahead of document lookups.
        # DISTINCT and LIMIT keep the subquery separate from the payload join.
        selected = """SELECT DISTINCT p.tenant,p.key,p.version,p.ordinal FROM postings p
            CROSS JOIN catalog v USING(tenant,key,version)
            CROSS JOIN heads h USING(tenant,key,version)
            WHERE p.tenant=:tenant AND p.term IN (""" + ",".join(":" + k for k in params) + """)
              AND (:collection IS NULL OR v.collection=:collection)""" + acl
    sql = """WITH selected AS (""" + selected + """ LIMIT 10001)
        SELECT v.key,v.version,v.title,v.collection,c.ordinal,c.start,c.end,c.heading,
            substr(v.text,c.start+1,c.end-c.start) AS quote,c.terms,c.model,c.vector
        FROM selected s CROSS JOIN chunks c USING(tenant,key,version,ordinal)
        CROSS JOIN versions v USING(tenant,key,version)
        WHERE v.operation!='delete'"""
    rows, budget = [], 32_000_000
    for row in db.execute(sql, args):
        budget -= len(row["terms"].encode()) + len(row["vector"].encode())
        if budget < 0 or len(rows) >= 10_000:
            raise Problem("候选索引超过 32 MB 或 10000 个分块，请限定集合。", 413)
        rows.append(dict(row))
    rows.sort(key=lambda row: (row["key"], row["ordinal"]))
    return total, rows
