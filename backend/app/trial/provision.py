"""Prepare the visitor-only PostgreSQL cluster and a pinned, public knowledge template."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

TEMPLATE = "xinfu_public_seed"
ADMIN = "xinfu_trial_service"
# Pin the reviewed public release. Importing a subsequently uploaded document requires a new seed.
GRAPH = "xinfu-2026.11.1-hpo-2025-11-24-ordo-4.8-orpha-2025-12-skin-mondo-2026-11-03-r1"
CORPUS = "891a7f8f51445041e3c01231"
BUNDLES = ("2dfe0976dc550783c52fbe0c8712d06af468e3c0f9530450b481f6c366e1cbae",
           "e946b6782f86b5a0eafb35d6c61a6156aaa6339259b82dbb21af94dc3061a417")
TABLES = {
    "knowledge_release": ("version", GRAPH), "knowledge_node": ("version", GRAPH),
    "knowledge_evidence": ("release", GRAPH), "knowledge_edge": ("version", GRAPH),
    "knowledge_alias": ("version", GRAPH), "knowledge_corpus": ("version", CORPUS),
    "knowledge_chunk": ("version", CORPUS),
}
ACTIVE_TABLES = ("knowledge_active", "knowledge_search_active")
PORT = 55439


def state_dir() -> Path:
    return Path(os.getenv("XINFU_TRIAL_ROOT", Path.home() / ".local/state/xinfu-trial")).resolve()


def admin_connection(root, database="postgres"):
    return psycopg.connect(dbname=database, host=str(root / "socket"), port=PORT, user=ADMIN,
                           password=(root / "admin-password").read_text(), autocommit=True)


def guest_name(key):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Invalid visitor lease")
    return "trial_" + key[:40]


def discard(root, name):
    with admin_connection(root) as c:
        identifier = sql.Identifier(name)
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(identifier))
        c.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(identifier))


def provision(root, name, password):
    identifier = sql.Identifier(name)
    with admin_connection(root) as c:
        c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT 60").format(identifier, sql.Literal(password)))
        with c.transaction():
            c.execute("SELECT pg_advisory_xact_lock(51738911)")
            spare = c.execute("SELECT datname FROM pg_database WHERE datname ~ '^xinfu_spare_[0-9a-f]{16}$' AND NOT datallowconn ORDER BY datname LIMIT 1").fetchone()
            if spare:
                c.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(spare[0]), identifier))
                c.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(identifier, identifier))
                c.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(identifier))
                c.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true").format(identifier))
        if not spare:
            c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER {} STRATEGY FILE_COPY").format(identifier, sql.Identifier(TEMPLATE), identifier))
            c.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(identifier))
    with admin_connection(root, name) as c, c.transaction():
        for table in (*TABLES, *ACTIVE_TABLES):
            c.execute(sql.SQL("ALTER TABLE public.{} OWNER TO {}").format(sql.Identifier(table), identifier))


def refill(root, capacity):
    """Pre-copy completely unused public databases. A used database is only ever destroyed."""
    if not (root / "seed/ready").is_file():
        return
    with admin_connection(root) as c:
        if not c.execute("SELECT pg_try_advisory_lock(51738912)").fetchone()[0]:
            return
        for _ in range(capacity):
            size = c.execute("SELECT count(*) FROM pg_database WHERE datname ~ '^(trial_[0-9a-f]{40}|xinfu_spare_[0-9a-f]{16})$'").fetchone()[0]
            if size >= capacity:
                break
            name = "xinfu_spare_" + secrets.token_hex(8)
            c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {} STRATEGY FILE_COPY ALLOW_CONNECTIONS false")
                      .format(sql.Identifier(name), sql.Identifier(TEMPLATE)))


def setup_pg(root, project):
    tools = project / ".local/sys/usr"
    bin_dir = tools / "lib/postgresql/18/bin"
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
           "LD_LIBRARY_PATH": str(tools / "lib/x86_64-linux-gnu")}
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    (root / "socket").mkdir(mode=0o700, exist_ok=True)
    secret = root / "admin-password"
    if not secret.exists():
        with os.fdopen(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(secrets.token_urlsafe(42))
    pgdata = root / "pgdata"
    if not (pgdata / "PG_VERSION").is_file():
        subprocess.run([bin_dir / "initdb", "-D", pgdata, "-U", ADMIN, "--pwfile", secret,
                        "--auth=scram-sha-256", "--encoding=UTF8", "--locale=C.UTF-8"], env=env, check=True)
    return bin_dir, env, pgdata


def seed(root, project, cfg):
    bin_dir, env, _ = setup_pg(root, project)
    url = make_url(cfg["XINFU_KNOWLEDGE_DSN"])
    # Files are generated once from reviewed public resources. No live session/cache directories enter the seed.
    assets = root / "seed"
    ready = assets / "ready"
    if ready.is_file():
        return
    assets.mkdir(mode=0o700, exist_ok=True)
    knowledge = project / "data/knowledge"
    lr = knowledge / "lightrag" / ("v1-" + CORPUS)
    target = assets / "lightrag" / lr.name
    shutil.copytree(lr, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("*.lock", "*llm_response_cache*", "*query_cache*"))
    for digest in BUNDLES:
        shutil.copytree(knowledge / "public_documents" / digest, assets / "public_documents" / digest, dirs_exist_ok=True)
    with admin_connection(root) as c:
        for default_db in ("postgres", "template1"):
            c.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(default_db)))
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(TEMPLATE)))
        c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(TEMPLATE)))
        c.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(TEMPLATE)))
    pg_env = {**env, "PGDATABASE": url.database, "PGUSER": url.username,
              "PGHOST": url.host or url.query["host"], "PGPORT": str(url.port or url.query["port"])}
    if url.password:
        pg_env["PGPASSWORD"] = url.password

    def schema_dump(section, c):
        tables = [item for table in (*TABLES, *ACTIVE_TABLES) for item in ("-t", "public." + table)]
        result = subprocess.run([bin_dir / "pg_dump", "--schema-only", "--no-owner", "--no-acl",
                                 "--section=" + section, *tables], capture_output=True, env=pg_env, check=True)
        source = "\n".join(line for line in result.stdout.decode().splitlines() if not line.startswith("\\"))
        c.execute(source)
        c.execute("SET search_path = public")

    with psycopg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False)) as source, admin_connection(root, TEMPLATE) as dest:
        dest.execute("CREATE EXTENSION vector")
        dest.execute("CREATE EXTENSION pg_trgm")
        schema_dump("pre-data", dest)
        for table, (column, release) in TABLES.items():
            query = sql.SQL("COPY (SELECT * FROM {} WHERE {} = {}) TO STDOUT (FORMAT binary)").format(
                sql.Identifier(table), sql.Identifier(column), sql.Literal(release))
            insert = sql.SQL("COPY {} FROM STDIN (FORMAT binary)").format(sql.Identifier(table))
            with source.cursor().copy(query) as incoming, dest.cursor().copy(insert) as outgoing:
                for block in incoming:
                    outgoing.write(block)
        dest.execute("INSERT INTO knowledge_active VALUES (1, %s)", (GRAPH,))
        dest.execute("INSERT INTO knowledge_search_active VALUES (1, %s)", (CORPUS,))
        if dest.execute("SELECT count(*) FROM knowledge_chunk").fetchone()[0] != 677:
            raise RuntimeError("Unexpected public seed chunk count")
        schema_dump("post-data", dest)
        dest.execute("ANALYZE")
    ready.write_text(CORPUS + "\n")


def main():
    from dotenv import dotenv_values
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["serve", "seed"])
    cli.add_argument("--project", type=Path, required=True)
    cli.add_argument("--service-env", type=Path)
    args = cli.parse_args()
    root, project = state_dir(), args.project.resolve()
    if args.action == "serve":
        bin_dir, env, pgdata = setup_pg(root, project)
        cmd = [str(bin_dir / "postgres"), "-D", str(pgdata), "-c", "listen_addresses=",
               "-c", "unix_socket_directories=" + str(root / "socket"), "-p", str(PORT)]
        os.execve(cmd[0], cmd, env)
    seed(root, project, dotenv_values(args.service_env or project / ".env"))
    refill(root, int(os.getenv("XINFU_TRIAL_CAPACITY", "4")))


if __name__ == "__main__":
    main()
