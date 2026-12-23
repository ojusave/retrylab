"""Repeat the lost-reply faults on PostgreSQL and MariaDB, where bookings can overlap.

Each booking is one stored call and one transaction. Clients and servers are real processes
that receive SIGKILL and SIGSTOP. Linux only. Needs the two servers installed and
psycopg and pymysql. Everything runs in throwaway directories on 127.0.0.1.

  python src/servers.py --repeats 20 --out results/servers.json
"""

import argparse
import glob
import json
import multiprocessing as mp
import os
import random
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

import psycopg
import pymysql

HOST = "127.0.0.1"
SHORT, LONG = 500, 60000  # lifetime of a request key, in milliseconds
DESIGNS = [
    "none",
    "key 500 ms",
    "key 60 s",
    "look",  # look for the order, count seats, insert; default isolation, nothing unique
    "look, serializable",  # the same steps at the strictest isolation level
    "unique",  # the same steps with a unique order ID
    "unique, lock",  # and the show's row locked first
]
FAULTS = [
    "reply lost",
    "client killed before sending",
    "client killed after commit",
    "client killed, request arrives late",
    "client paused, request arrives late",
    "server killed after commit",
    "ten calls at once",
]

STATUS = [
    "server killed after commit",
    "COMMIT arrives late",
    "server killed before COMMIT, after another customer commits",
    "server killed before COMMIT",
]

POSTGRES = """
CREATE TABLE shows(run text PRIMARY KEY, cap int);
CREATE TABLE booking(run text, intent text, attempt text);
CREATE INDEX ON booking(run);
CREATE TABLE booking_u(run text, intent text UNIQUE, attempt text);
CREATE INDEX ON booking_u(run);
CREATE TABLE request_key(k text PRIMARY KEY, expires timestamptz);
CREATE FUNCTION reserve(design text, r text, a text, ttl int) RETURNS text LANGUAGE plpgsql AS $$
DECLARE n int; c int; u boolean := design LIKE 'unique%';
BEGIN
  IF design = 'unique, lock' THEN SELECT cap INTO c FROM shows WHERE run = r FOR UPDATE;
  ELSE SELECT cap INTO c FROM shows WHERE run = r; END IF;
  IF design LIKE 'key%' THEN
    DELETE FROM request_key WHERE k = r AND expires <= clock_timestamp();
    INSERT INTO request_key VALUES (r, clock_timestamp() + ttl * interval '1 ms')
      ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN 'booked'; END IF;
  ELSIF u THEN
    IF EXISTS (SELECT 1 FROM booking_u WHERE intent = r) THEN RETURN 'booked'; END IF;
  ELSIF design LIKE 'look%' THEN
    IF EXISTS (SELECT 1 FROM booking WHERE run = r AND intent = r) THEN RETURN 'booked'; END IF;
  END IF;
  IF u THEN SELECT count(*) INTO n FROM booking_u WHERE run = r;
  ELSE SELECT count(*) INTO n FROM booking WHERE run = r; END IF;
  IF n >= c THEN
    DELETE FROM request_key WHERE k = r;
    RETURN 'full';
  END IF;
  IF u THEN INSERT INTO booking_u VALUES (r, r, a) ON CONFLICT DO NOTHING;
  ELSE INSERT INTO booking VALUES (r, r, a); END IF;
  RETURN 'booked';
END $$;
"""

MARIADB = [
    "CREATE TABLE shows(run varchar(64) PRIMARY KEY, cap int) ENGINE=InnoDB",
    "CREATE TABLE booking(run varchar(64), intent varchar(64), attempt varchar(64), KEY(run))"
    " ENGINE=InnoDB",
    "CREATE TABLE booking_u(run varchar(64), intent varchar(64) UNIQUE, attempt varchar(64),"
    " KEY(run)) ENGINE=InnoDB",
    "CREATE TABLE request_key(k varchar(64) PRIMARY KEY, expires datetime(6)) ENGINE=InnoDB",
    """CREATE PROCEDURE reserve(design varchar(20), r varchar(64), a varchar(64), ttl int)
b: BEGIN
  DECLARE n int; DECLARE c int; DECLARE hit int DEFAULT 0;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
  START TRANSACTION;
  IF design = 'unique, lock' THEN SELECT cap INTO c FROM shows WHERE run = r FOR UPDATE;
  ELSE SELECT cap INTO c FROM shows WHERE run = r; END IF;
  IF design LIKE 'key%' THEN
    -- One statement. A separate DELETE of a missing key locks a gap and makes callers deadlock.
    INSERT INTO request_key VALUES (r, NOW(6) + INTERVAL ttl * 1000 MICROSECOND)
      ON DUPLICATE KEY UPDATE expires = IF(expires <= NOW(6), VALUES(expires), expires);
    IF ROW_COUNT() = 0 THEN COMMIT; SELECT 'booked'; LEAVE b; END IF;
  ELSEIF design LIKE 'unique%' THEN SELECT count(*) INTO hit FROM booking_u WHERE intent = r;
  ELSEIF design LIKE 'look%' THEN
    SELECT count(*) INTO hit FROM booking WHERE run = r AND intent = r;
  END IF;
  IF hit > 0 THEN COMMIT; SELECT 'booked'; LEAVE b; END IF;
  IF design LIKE 'unique%' THEN SELECT count(*) INTO n FROM booking_u WHERE run = r;
  ELSE SELECT count(*) INTO n FROM booking WHERE run = r; END IF;
  IF n >= c THEN
    DELETE FROM request_key WHERE k = r; COMMIT; SELECT 'full'; LEAVE b;
  END IF;
  IF design LIKE 'unique%' THEN INSERT IGNORE INTO booking_u VALUES (r, r, a);
  ELSE INSERT INTO booking VALUES (r, r, a); END IF;
  COMMIT; SELECT 'booked';
END""",
]


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def wait_for(test):
    for _ in range(6000):
        if test():
            return
        time.sleep(0.005)
    raise RuntimeError("timed out")


def stopped(pid):
    return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "T"


class Database:
    def __init__(self):
        self.dir, self.port = tempfile.mkdtemp(prefix="retrylab-", dir="/tmp"), free_port()
        # Both servers refuse to run as root, so hand the directory to their own account.
        self.owner = {}
        if os.geteuid() == 0:
            os.chmod(self.dir, 0o755)
            shutil.chown(self.dir, self.user, self.user)
            self.owner = {"user": self.user, "group": self.user, "extra_groups": []}
        self.init()
        self.start()
        self.schema()

    def run(self, command):
        subprocess.run(
            command, cwd=self.dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            **self.owner,
        )

    def start(self):
        log = open(self.dir + "/log", "ab")
        self.proc = subprocess.Popen(
            self.command(), cwd=self.dir, stdout=log, stderr=log, start_new_session=True, **self.owner
        )
        for _ in range(3000):
            assert self.proc.poll() is None, open(self.dir + "/log").read()[-2000:]
            try:
                self.connect().close()
                return
            except (psycopg.Error, pymysql.Error, OSError):
                time.sleep(0.02)
        raise RuntimeError("server did not start")

    def kill(self):
        found = subprocess.run(
            ["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True, check=False
        )
        children = [int(p) for p in found.stdout.split()]
        for pid in [self.proc.pid, *children]:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.proc.wait()
        wait_for(lambda: not any(os.path.exists(f"/proc/{p}") for p in children))

    def ask(self, sql, args=None):
        c = self.connect()
        cur = c.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if cur.description else None
        c.close()
        return rows

    def seats(self, run):
        both = " UNION ALL ".join(f"SELECT attempt FROM {t} WHERE run=%s" for t in ("booking", "booking_u"))
        return sorted(r[0] for r in self.ask(both, (run, run)))

    def book(self, design, run, attempt, conn=None):
        c = conn or self.connect()
        cur = c.cursor()
        if design.endswith("serializable"):
            cur.execute(self.strict)
        while True:
            try:
                cur.execute(self.call, (design, run, attempt, SHORT if design == "key 500 ms" else LONG))
                reply = cur.fetchone()[0]
                c.close()
                return reply
            except (psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected):
                pass
            except pymysql.OperationalError as e:
                if e.args[0] != 1213:  # deadlock
                    raise
            # The server says it rolled back, so trying again is safe.
            time.sleep(random.uniform(0, 0.02))


class Postgres(Database):
    name, user = "PostgreSQL", "postgres"
    call = "SELECT reserve(%s::text, %s::text, %s::text, %s::int)"
    strict = "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL SERIALIZABLE"
    bin = (sorted(glob.glob("/usr/lib/postgresql/*/bin")) or [""])[-1]

    def tool(self, name):
        return shutil.which(name) or f"{self.bin}/{name}"

    def init(self):
        self.run([self.tool("initdb"), "-D", self.dir + "/data", "-A", "trust", "-U", "postgres"])

    def command(self):
        return [self.tool("postgres"), "-D", self.dir + "/data", "-p", str(self.port), "-k", self.dir,
                "-c", "listen_addresses=" + HOST]

    def connect(self, port=None):
        return psycopg.connect(host=HOST, port=port or self.port, user="postgres", dbname="postgres",
                               autocommit=True, sslmode="disable", gssencmode="disable")

    def schema(self):
        self.ask(POSTGRES)

    def version(self):
        return self.ask("SHOW server_version")[0][0].split()[0], self.ask("SHOW transaction_isolation")[0][0]


class MariaDB(Database):
    name, user, db = "MariaDB", "mysql", None
    call = "CALL reserve(%s, %s, %s, %s)"
    strict = "SET SESSION TRANSACTION ISOLATION LEVEL SERIALIZABLE"

    def init(self):
        self.run(["mariadb-install-db", "--no-defaults", "--datadir=" + self.dir + "/data",
                  "--auth-root-authentication-method=normal", "--skip-test-db"])

    def command(self):
        return [shutil.which("mariadbd") or "/usr/sbin/mariadbd", "--no-defaults",
                "--datadir=" + self.dir + "/data", "--port=" + str(self.port), "--bind-address=" + HOST,
                "--socket=" + self.dir + "/sock", "--pid-file=" + self.dir + "/pid", "--skip-name-resolve"]

    def connect(self, port=None):
        return pymysql.connect(host=HOST, port=port or self.port, user="root", database=self.db,
                               autocommit=True, read_timeout=60)

    def schema(self):
        self.ask("CREATE DATABASE retrylab")
        self.db = "retrylab"
        for sql in MARIADB:
            self.ask(sql)

    def version(self):
        return self.ask("SELECT version()")[0][0].split("-")[0], self.ask("SELECT @@tx_isolation")[0][0].lower()


class Relay:
    """A network hop that passes traffic, then holds the booking until told to deliver it."""

    def __init__(self, port):
        self.to, self.held, self.release, self.done = port, *(threading.Event() for _ in range(3))
        self.sock = socket.create_server((HOST, 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.forward, daemon=True).start()

    def forward(self):
        client, _ = self.sock.accept()
        server = socket.create_connection((HOST, self.to))
        threading.Thread(target=self.back, args=(server, client), daemon=True).start()
        while data := client.recv(65536):
            if b"reserve" in data:
                self.held.set()
                self.release.wait()
                server.sendall(data)
                self.done.wait(30)
                break
            server.sendall(data)
        for s in (server, client):
            try:
                s.shutdown(socket.SHUT_RDWR)  # wakes the other thread, so the socket really closes
            except OSError:
                pass
            s.close()
        self.sock.close()

    def back(self, server, client):
        try:
            while data := server.recv(65536):
                if self.release.is_set():
                    self.done.set()
                client.sendall(data)
        except OSError:
            pass


def first_client(db, design, run, fault, port, ready, go):
    if fault == "client killed before sending":
        ready.set()
        time.sleep(60)
    c = db.connect(port)
    if fault == "client paused, request arrives late":
        os.kill(os.getpid(), signal.SIGSTOP)
    db.book(design, run, "first", c)
    if fault != "client paused, request arrives late":
        go.wait()  # the reply is never passed on


def one_of_ten(db, design, run, attempt, gate, out):
    c = db.connect()
    gate.wait()
    out.put(db.book(design, run, attempt, c))


def together(db, design, run):
    gate, out = mp.Barrier(10), mp.Queue()
    ps = [
        mp.Process(target=one_of_ten, args=(db, design, run, f"call{i}", gate, out), daemon=True)
        for i in range(10)
    ]
    for p in ps:
        p.start()
    said = {out.get(timeout=60) for _ in ps}
    for p in ps:
        p.join()
    return {"seats": len(db.seats(run)), "told_full": "full" in said}


def trial(db, design, cap, fault):
    run = str(uuid.uuid4())
    db.ask("INSERT INTO shows VALUES (%s, %s)", (run, cap))
    if fault == "ten calls at once":
        return together(db, design, run)
    relay = Relay(db.port) if fault == "client killed, request arrives late" else None
    paused = fault == "client paused, request arrives late"
    ready, go = mp.Event(), mp.Event()
    p = mp.Process(
        target=first_client, args=(db, design, run, fault, relay and relay.port, ready, go), daemon=True
    )
    p.start()
    if paused:
        wait_for(lambda: stopped(p.pid))
    else:
        if fault == "client killed before sending":
            assert ready.wait(30)
        elif relay:
            assert relay.held.wait(30)
        else:
            wait_for(lambda: db.seats(run) == ["first"])
        if fault == "server killed after commit":
            db.kill()
        if fault == "reply lost":
            go.set()
        else:
            os.kill(p.pid, signal.SIGKILL)
        p.join()
    gap = 0.8 if design == "key 500 ms" else 0
    time.sleep(gap)
    if fault == "server killed after commit":
        db.start()
    reply = db.book(design, run, "retry")
    time.sleep(gap)
    if relay:
        relay.release.set()
        assert relay.done.wait(30)
    if paused:
        os.kill(p.pid, signal.SIGCONT)
        p.join()
    rows = db.seats(run)
    return {"reply": reply, "seats": len(rows), "booked_by": rows}


def open_transaction(db, run, when, out):
    c = db.connect()
    c.autocommit = False
    out.put(c.execute("SELECT pg_current_xact_id()::text").fetchone()[0])
    c.execute("INSERT INTO booking VALUES (%s, %s, 'first')", (run, run))
    if when != "server killed after commit":
        os.kill(os.getpid(), signal.SIGSTOP)
    c.commit()
    time.sleep(60 if when == "server killed after commit" else 0)


def ask_status(db, when):
    """The caller saved its transaction ID, lost the COMMIT reply, and asks pg_xact_status."""
    run, out = str(uuid.uuid4()), mp.Queue()
    p = mp.Process(target=open_transaction, args=(db, run, when, out), daemon=True)
    p.start()
    xid = out.get(timeout=30)

    def look():
        try:
            said = db.ask("SELECT pg_xact_status(%s::xid8)", (xid,))[0][0]
        except psycopg.errors.InvalidParameterValue:
            said = "error: in the future"
        return [said, len(db.seats(run))]

    if when == "server killed after commit":
        wait_for(lambda: db.seats(run) == ["first"])
    else:
        wait_for(lambda: stopped(p.pid))
    if when == "COMMIT arrives late":
        early = look()
        os.kill(p.pid, signal.SIGCONT)
        p.join()
        return {"at_inspection": early, "final": look()}
    if when == "server killed before COMMIT, after another customer commits":
        # That commit flushes the log, so the server will remember the caller's transaction ID.
        db.ask("INSERT INTO booking VALUES ('other', 'other', 'other')")
    db.kill()
    os.kill(p.pid, signal.SIGKILL)
    p.join()
    db.start()
    early = look()
    # Other customers keep booking until the server has moved past the caller's transaction ID.
    while int(db.ask("INSERT INTO booking VALUES ('other', 'other', 'other')"
                     " RETURNING pg_current_xact_id()::text")[0][0]) < int(xid):
        pass
    return {"at_inspection": early, "final": look()}


def repeat(n, f, *args):
    seen = Counter(json.dumps(f(*args)) for _ in range(n))
    return [json.loads(k) | {"runs": v} for k, v in sorted(seen.items())]


def record(cls, repeats):
    db = cls()
    version, isolation = db.version()
    res = {"version": version, "isolation": isolation, "repeats": repeats, "booking": []}
    try:
        for fault in FAULTS:
            n = 10 * repeats if fault == "ten calls at once" else repeats
            for design in DESIGNS:
                for cap in (1, 2):
                    seen = repeat(n, trial, db, design, cap, fault)
                    res["booking"].append({"fault": fault, "design": design, "cap": cap, "seen": seen})
                    print(cls.name, "|", fault, "|", design, "|", cap, "|", seen, flush=True)
        if cls is Postgres:
            res["status"] = {}
            for when in STATUS:
                res["status"][when] = repeat(repeats, ask_status, db, when)
                print("pg_xact_status |", when, "|", res["status"][when], flush=True)
    finally:
        db.kill()
        shutil.rmtree(db.dir, ignore_errors=True)
    return res


if __name__ == "__main__":
    mp.set_start_method("fork")
    a = argparse.ArgumentParser()
    a.add_argument("--repeats", type=int, default=20)
    a.add_argument("--only", choices=["PostgreSQL", "MariaDB"])
    a.add_argument("--out", type=Path, default=Path("servers.json"))
    a = a.parse_args()
    chosen = [c for c in (Postgres, MariaDB) if a.only in (None, c.name)]
    a.out.write_text(json.dumps({c.name: record(c, a.repeats) for c in chosen}, indent=2) + "\n")
