"""Kill the first worker of a Powertools-wrapped booking, then retry the same key.

The decorator uses its own DynamoDBPersistenceLayer against a local emulator (moto).
Workers are separate processes that receive real SIGKILL and SIGSTOP signals.
Bookings live in a separate SQLite or DuckDB file. Linux only. No AWS service is used.
"""

import argparse
import json
import logging
import multiprocessing as mp
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
import warnings
from collections import Counter
from itertools import product
from pathlib import Path

warnings.filterwarnings("ignore")
logging.disable(logging.CRITICAL)
for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
    os.environ[name] = "local"
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"

FAULTS = [
    "reply_lost",
    "exception_after_commit",
    "kill_before_sql",
    "kill_after_commit",
    "kill_in_flight",
    "pause_before_sql",
]
SHORT, LONG = 500, 60000  # in-progress lifetime of the first call, in milliseconds
REPLIES = {"IdempotencyAlreadyInProgressError": "in_progress"}


def client(url):
    import boto3

    return boto3.client("dynamodb", endpoint_url=url)


def records(url, table):
    items = client(url).scan(TableName=table, ConsistentRead=True)["Items"]
    return {i["id"]["S"]: i["status"]["S"] for i in items}


def open_db(engine, path):
    if engine == "SQLite":
        import sqlite3

        return sqlite3.connect(path, isolation_level=None, timeout=10)
    import duckdb

    for _ in range(500):  # DuckDB admits one writing process at a time
        try:
            return duckdb.connect(path)
        except duckdb.IOException:
            time.sleep(0.01)
    raise RuntimeError("database stayed locked")


def create(engine, path, guard):
    db = open_db(engine, path)
    db.execute(
        "create table tickets(intent varchar"
        + (" unique" if guard else "")
        + ", attempt varchar)"
    )
    db.close()


def attempts(engine, path):
    db = open_db(engine, path)
    rows = [r[0] for r in db.execute("select attempt from tickets").fetchall()]
    db.close()
    return rows


def book(engine, path, cap, guard, attempt):
    db = open_db(engine, path)

    def count(where):
        return db.execute("select count(*) from tickets where " + where).fetchone()[0]

    db.execute("begin")
    if guard and count("intent='A'"):
        reply = "booked"
    elif count("1=1") >= cap:
        reply = "full"
    else:
        db.execute(f"insert into tickets values ('A','{attempt}')")
        reply = "booked"
    db.execute("commit")
    db.close()
    return reply


class Log:
    """Append-only file, so a killed worker cannot leave a lock behind."""

    def __init__(self, path):
        self.path = path

    def add(self, *event):
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        os.write(fd, (json.dumps(event) + "\n").encode())
        os.close(fd)

    def read(self):
        return [json.loads(line) for line in open(self.path)]


class Context:
    """The one Lambda context method that the decorator reads."""

    def __init__(self, ms):
        self.end = time.time() + ms / 1000

    def get_remaining_time_in_millis(self):
        return max(0, int((self.end - time.time()) * 1000))


def worker(url, table, setting, key, attempt, lifetime, ready, log):
    from aws_lambda_powertools.utilities.idempotency import (
        DynamoDBPersistenceLayer,
        IdempotencyConfig,
        idempotent_function,
    )

    engine, path, cap, guard, fault = setting
    fault = fault if attempt == "first" else None
    config = IdempotencyConfig(lambda_context=Context(lifetime))
    store = DynamoDBPersistenceLayer(table_name=table, boto3_client=client(url))

    def stop_here():
        ready.set()
        time.sleep(60)

    @idempotent_function(
        data_keyword_argument="payload", config=config, persistence_store=store
    )
    def reserve(payload):
        log.add("call", attempt)
        if fault in ("kill_before_sql", "kill_in_flight"):
            stop_here()
        if fault == "pause_before_sql":
            ready.set()
            os.kill(os.getpid(), signal.SIGSTOP)
        reply = book(engine, path, cap, guard, attempt)
        if fault == "exception_after_commit":
            raise RuntimeError("after SQL commit")
        if fault == "kill_after_commit":
            stop_here()
        return reply

    try:
        reply = reserve(payload={"request": key})
    except Exception as e:
        reply = type(e).__name__
    log.add("reply", attempt, REPLIES.get(reply, reply))


def network(setting, release):
    """Hold a write that has left the first worker. Commit it when released."""
    release.wait()
    book(*setting[:4], "first")


def stopped(pid):
    return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "T"


def trial(url, table, engine, cap, guard, fault, retry):
    with tempfile.TemporaryDirectory(prefix="crash-") as tmp:
        path = tmp + "/test.db"
        setting = (engine, path, cap, guard, fault)
        create(engine, path, guard)
        log, key = Log(tmp + "/events"), str(uuid.uuid4())
        ready, release = mp.Event(), mp.Event()
        known = set(records(url, table))

        def status():
            new = {k: v for k, v in records(url, table).items() if k not in known}
            assert len(new) <= 1
            return next(iter(new.values()), "deleted")

        def start(attempt, lifetime):
            p = mp.Process(
                target=worker,
                args=(url, table, setting, key, attempt, lifetime, ready, log),
            )
            p.start()
            return p

        late = None
        if fault == "kill_in_flight":
            late = mp.Process(target=network, args=(setting, release))
            late.start()
        lifetime = SHORT if retry == "after" else LONG
        began = time.time()
        first = start("first", lifetime)
        if fault.startswith("kill"):
            assert ready.wait(30)
            os.kill(first.pid, signal.SIGKILL)
            first.join()
            assert first.exitcode == -signal.SIGKILL
        elif fault == "pause_before_sql":
            assert ready.wait(30)
            while not stopped(first.pid):
                time.sleep(0.005)
        else:
            first.join()
        before = status()
        if retry == "after":
            time.sleep(max(0, began + lifetime / 1000 + 0.3 - time.time()))
        start("retry", LONG).join()

        record, seen = status(), attempts(engine, path)
        if late:
            release.set()
            late.join()
        if fault == "pause_before_sql":
            os.kill(first.pid, signal.SIGCONT)
            first.join()
        events = log.read()
        reply = [e[2] for e in events if e[:2] == ["reply", "retry"]]
        assert len(reply) == 1
        return {
            "before": before,
            "reply": reply[0],
            "record": record,
            "seen": len(seen),
            "original": int("first" in seen),
            "effects": len(attempts(engine, path)),
            "calls": sum(e[0] == "call" for e in events),
        }


def run_slice(url, engine, cap, guard, repeats):
    table = f"idempotency_{engine}_{cap}_{guard}"
    client(url).create_table(
        TableName=table,
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
    )
    rows = []
    for fault, retry in product(FAULTS, ["before", "after"]):
        seen = Counter(
            json.dumps(trial(url, table, engine, cap, bool(guard), fault, retry))
            for _ in range(repeats)
        )
        if len(seen) != 1:
            raise SystemExit(f"runs differ: {engine, cap, guard, fault, retry, seen}")
        case = {"cap": cap, "guard": bool(guard), "fault": fault, "retry": retry}
        rows.append(case | json.loads(next(iter(seen))))
    return rows


def versions():
    import sqlite3
    from importlib.metadata import version

    return {
        "powertools": version("aws-lambda-powertools"),
        "moto": version("moto"),
        "SQLite": sqlite3.sqlite_version,
        "DuckDB": version("duckdb"),
    }


def run(repeats):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    server = subprocess.Popen(
        [sys.executable, "-m", "moto.server", "-H", "127.0.0.1", "-p", str(port)],
        **quiet,
    )
    try:
        for _ in range(300):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        slices = list(product(["SQLite", "DuckDB"], [1, 2], [0, 1]))
        jobs = [
            subprocess.Popen(
                [sys.executable, __file__, "--repeats", str(repeats), "--slice", url]
                + list(map(str, s)),
                stdout=subprocess.PIPE,
                text=True,
            )
            for s in slices
        ]
        found = {"SQLite": [], "DuckDB": []}
        for (engine, _, _), job in zip(slices, jobs):
            out, _ = job.communicate()
            if job.returncode:
                raise SystemExit(f"{engine} slice failed")
            found[engine] += json.loads(out)
    finally:
        server.terminate()
    assert found["SQLite"] == found["DuckDB"] and len(found["SQLite"]) == 48
    return {"versions": versions(), "repeats": repeats, "rows": found["SQLite"]}


if __name__ == "__main__":
    mp.set_start_method("fork")
    p = argparse.ArgumentParser()
    p.add_argument("--repeats", type=int, default=20)
    p.add_argument("--out", type=Path, default=Path("crash.json"))
    p.add_argument("--slice", nargs=4, help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.slice:
        url, engine, cap, guard = a.slice
        print(json.dumps(run_slice(url, engine, int(cap), int(guard), a.repeats)))
    else:
        res = run(a.repeats)
        a.out.write_text(json.dumps(res, indent=2) + "\n")
        print(len(res["rows"]) * 2, "cases,", a.repeats, "identical runs each")
