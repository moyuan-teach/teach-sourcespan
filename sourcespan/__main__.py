"""Run with python3 -m sourcespan --help."""
import argparse
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import tempfile

from .contracts import Problem
from .demo import seed
from .http import Server
from .providers import Providers
from .service import Library
from .store import Store


def default_db():
    current = Path(".sourcespan/library.sqlite3")
    previous = Path(".evidence-rag/library.sqlite3")
    return previous if not current.exists() and previous.is_file() else current


def cli():
    program = "python3 -m sourcespan" if Path(sys.argv[0]).name == "__main__.py" else None
    parser = argparse.ArgumentParser(prog=program, description="SourceSpan · 本地 RAG 知识库")
    parser.add_argument("--db", type=Path, default=default_db())
    commands = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("demo", "serve"):
        server = commands.add_parser(cmd)
        server.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "0.0.0.0"])
        server.add_argument("--port", type=int, default=8766)
    issue = commands.add_parser("issue")
    issue.add_argument("tenant")
    issue.add_argument("name")
    issue.add_argument("--role", choices=["reader", "admin"], default="reader")
    issue.add_argument("--rotate", action="store_true")
    commands.add_parser("backup").add_argument("output", type=Path)
    commands.add_parser("check")
    for cmd in ("ingest", "evaluate"):
        commands.add_parser(cmd).add_argument("file", type=Path)
    ask = commands.add_parser("ask")
    ask.add_argument("question")
    ask.add_argument("--mode", choices=["keyword", "vector", "hybrid"], default="hybrid")
    ask.add_argument("--collection")
    ask.add_argument("-k", type=int, default=3)
    return parser.parse_args()


def serve(args, store, demo=False):
    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    app = Library(store) if demo else Library(
        store, Providers.configured(), os.getenv("RAG_CANDIDATES", "auto"))
    with Server((args.host, args.port), app, seed(store) if demo else None) as server:
        print(f"SourceSpan · {'临时演示' if demo else '持久知识库'} · "
              f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


def main():
    args = cli()
    os.umask(0o077)
    if args.cmd == "demo":
        with tempfile.TemporaryDirectory(prefix="sourcespan-") as tmp:
            return serve(args, Store(Path(tmp) / "demo.sqlite3"), True)
    if args.cmd != "issue" and not args.db.is_file():
        raise Problem("数据库不存在，请先用 issue 创建首个账号。")
    store = Store(args.db, initialize=args.cmd == "issue")
    if args.cmd == "issue":
        print(store.issue(args.tenant, args.name, args.role, args.rotate))
        return
    if args.cmd == "serve":
        return serve(args, store)
    if args.cmd == "backup":
        # Reserve the destination before SQLite opens it. Never overwrite backups.
        with args.output.open("xb"):
            pass
        dest = sqlite3.connect(args.output)
        try:
            with store.connect() as db:
                db.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise Problem("备份校验失败。")
        finally:
            dest.close()
        print("备份已校验。")
        return
    if args.cmd == "check":
        with store.connect() as db:
            if (db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or db.execute("PRAGMA foreign_key_check").fetchone()):
                raise Problem("数据库完整性校验失败。")
        print("ok")
        return
    user = store.authenticate(os.getenv("RAG_TOKEN", ""))
    app = Library(store, Providers.configured(), os.getenv("RAG_CANDIDATES", "auto"))
    if args.cmd == "ask":
        result = app.query(user, {"question": args.question, "mode": args.mode,
                                  "collection": args.collection, "k": args.k})
    else:
        if args.file.stat().st_size > 1_000_000:
            raise Problem("输入文件过大。")
        data = json.loads(args.file.read_text(encoding="utf-8"))
        result = app.ingest(user, data) if args.cmd == "ingest" else app.evaluate(user, data)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.cmd == "evaluate" and result["passed"] != result["total"]:
        return 1


def entrypoint():
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (Problem, OSError, sqlite3.Error, ValueError) as error:
        print(f"错误 · {error}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    entrypoint()
