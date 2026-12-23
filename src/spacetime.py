"""Lose the reply to a SpacetimeDB call, retry it, and count the seats booked.

Clients are separate processes that receive real SIGKILL and SIGSTOP signals, and the
database server itself is killed and restarted. Linux only. Nothing leaves this machine.

  sh src/spacetime_module/build_server.sh WORKDIR
  python src/spacetime.py --server PATH/spacetimedb-standalone --module PATH/retry_test.wasm
"""

import argparse
import http.client
import http.server
import json
import multiprocessing as mp
import os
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

HOST = "127.0.0.1"
SHORT, LONG = 500, 60000  # lifetime of a request key, in milliseconds
DESIGNS = ["none", "key 500 ms", "key 60 s", "intent"]
FAULTS = [
    "reply lost",
    "client killed before sending",
    "client killed after commit",
    "client killed, request arrives late",
    "client paused, request arrives late",
    "server killed after commit",
    "ten calls at once",
]


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, binary, module):
        self.binary, self.module = binary, Path(module).read_bytes()
        self.dir, self.port, self.token = tempfile.mkdtemp(prefix="stdb-"), free_port(), None
        self.start()
        self.token = json.loads(self.http("POST", "/v1/identity")[1])["token"]
        status, body = self.http("PUT", "/v1/database/retry?host_type=Wasm", self.module)
        assert status == 200, body

    def start(self):
        log = open(self.dir + "/server.log", "ab")
        self.proc = subprocess.Popen(
            [self.binary, "start", "--listen-addr", f"{HOST}:{self.port}", "--non-interactive",
             "--data-dir", self.dir + "/data", "--jwt-key-dir", self.dir + "/keys"],
            stdout=log, stderr=log,
        )
        for _ in range(3000):
            assert self.proc.poll() is None, open(self.dir + "/server.log").read()[-3000:]
            try:
                if self.http("GET", "/v1/ping")[0] == 200:
                    return
            except OSError:
                time.sleep(0.01)
        raise RuntimeError("server did not start")

    def kill(self):
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait()

    def headers(self):
        h = {"Content-Type": "application/json"}
        return h | ({"Authorization": "Bearer " + self.token} if self.token else {})

    def http(self, method, path, body=b"", port=None):
        c = http.client.HTTPConnection(HOST, port or self.port, timeout=60)
        c.request(method, path, body, self.headers())
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def sql(self, text):
        for _ in range(500):  # the database loads shortly after a restart
            status, body = self.http("POST", "/v1/database/retry/sql", text)
            if status == 200:
                return json.loads(body)[0]["rows"]
            time.sleep(0.02)
        raise RuntimeError(body)

    def seats(self, run):
        return [r[3] for r in self.sql(f"SELECT * FROM booking WHERE run = '{run}'")]

    def request(self, design, run, cap, attempt):
        ttl = SHORT if design == "key 500 ms" else LONG
        name, args = {
            "none": ("reserve_plain", [run, cap, attempt, False]),
            "key 500 ms": ("reserve_key", [run, cap, attempt, ttl]),
            "key 60 s": ("reserve_key", [run, cap, attempt, ttl]),
            "intent": ("reserve_intent", [run, cap, attempt]),
        }[design]
        return f"/v1/database/retry/call/{name}", json.dumps(args)


def answer(status, body):
    if status == 200:
        return "booked"
    return "full" if (status, body) == (530, "full") else f"{status} {body}"


def send(server, request, port=None):
    """Send a call and leave the reply unread."""
    path, body = request
    c = http.client.HTTPConnection(HOST, port or server.port, timeout=60)
    c.request("POST", path, body, server.headers())
    return c


def first_client(server, request, fault, port, ready, done):
    if fault == "client killed before sending":
        ready.set()
        time.sleep(60)
    if fault == "client paused, request arrives late":
        ready.set()
        os.kill(os.getpid(), signal.SIGSTOP)
    c = send(server, request, port)
    if fault == "reply lost":
        done.wait()
        c.close()
    elif fault == "client paused, request arrives late":
        c.getresponse().read()
    else:
        time.sleep(60)


def one_of_ten(server, request, gate, out):
    gate.wait()
    out.put(answer(*server.http("POST", *request)))


class Relay:
    """A network hop that holds one request until it is told to deliver it."""

    def __init__(self, server):
        self.server, self.held, self.release = server, threading.Event(), threading.Event()
        self.sock = socket.create_server((HOST, 0))
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self.run)
        self.thread.start()

    def run(self):
        c, _ = self.sock.accept()
        data = b""
        while True:
            data += c.recv(65536)
            head, _, body = data.partition(b"\r\n\r\n")
            size = [x for x in head.split(b"\r\n") if x.lower().startswith(b"content-length")]
            if size and len(body) >= int(size[0].split(b":")[1]):
                break
        self.held.set()
        self.release.wait()
        with socket.create_connection((HOST, self.server.port)) as s:
            s.sendall(data)
            assert s.recv(65536)
        c.close()
        self.sock.close()


def wait_for(test):
    for _ in range(6000):
        if test():
            return
        time.sleep(0.005)
    raise RuntimeError("timed out")


def stopped(pid):
    return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "T"


def trial(server, design, cap, fault):
    run = str(uuid.uuid4())
    if fault == "ten calls at once":
        gate, out = mp.Barrier(10), mp.Queue()
        calls = [server.request(design, run, cap, f"call{i}") for i in range(10)]
        ps = [mp.Process(target=one_of_ten, daemon=True, args=(server, c, gate, out)) for c in calls]
        [p.start() for p in ps]
        said = Counter(out.get() for _ in ps)
        [p.join() for p in ps]
        seats = len(server.seats(run))
        assert set(said) <= {"booked", "full"}, said
        return {"reply": "mixed" if len(said) > 1 else next(iter(said)), "seats": seats}

    relay = Relay(server) if fault == "client killed, request arrives late" else None
    ready, done = mp.Event(), mp.Event()
    p = mp.Process(
        target=first_client,
        daemon=True,
        args=(server, server.request(design, run, cap, "first"), fault, relay and relay.port, ready, done),
    )
    p.start()
    if fault == "client paused, request arrives late":
        assert ready.wait(30)
        wait_for(lambda: stopped(p.pid))
    else:
        if fault == "client killed before sending":
            assert ready.wait(30)
        elif relay:
            assert relay.held.wait(30)
        else:
            wait_for(lambda: server.seats(run) == ["first"])
        if fault == "server killed after commit":
            server.kill()
        if fault == "reply lost":
            done.set()
        else:
            os.kill(p.pid, signal.SIGKILL)
        p.join()
    gap = 0.8 if design == "key 500 ms" else 0
    time.sleep(gap)
    if fault == "server killed after commit":
        server.start()
        server.seats(run)
    reply = answer(*server.http("POST", *server.request(design, run, cap, "retry")))
    time.sleep(gap)
    if relay:
        relay.release.set()
        relay.thread.join()
    if fault == "client paused, request arrives late":
        os.kill(p.pid, signal.SIGCONT)
        p.join()
    rows = sorted(server.seats(run))
    return {"reply": reply, "seats": len(rows), "booked_by": rows}


def rolled_back(server):
    """A crash inside the call, after the insert, must leave nothing behind."""
    run = str(uuid.uuid4())
    status, _ = server.http("POST", "/v1/database/retry/call/reserve_plain", json.dumps([run, 2, "first", True]))
    return {"status": status, "seats": len(server.seats(run))}


def early_reply(server, confirmed):
    """Kill the server the moment it says yes. Is the booking still there?

    By default the server replies after the booking is durable. With confirmed=false it may
    reply earlier, so the number of lost bookings varies from run to run.
    """
    run = str(uuid.uuid4())
    path, body = server.request("intent", run, 2, "first")
    status, _ = server.http("POST", path + "?confirmed=" + confirmed, body)
    server.kill()
    server.start()
    return {"status": status, "seats": len(server.seats(run))}


class Bank(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, dedupe):
        self.dedupe, self.charges, self.lock = dedupe, [], threading.Lock()
        self.charged, self.answer = threading.Event(), threading.Event()
        super().__init__((HOST, 0), BankHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://{HOST}:{self.server_address[1]}"


class BankHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        run = self.path.split("/")[1]
        with self.server.lock:
            if not (self.server.dedupe and run in self.server.charges):
                self.server.charges.append(run)
        self.server.charged.set()
        self.server.answer.wait(30)
        try:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except OSError:
            pass

    def log_message(self, *_):
        pass


def payment(server, dedupe, fault):
    run, bank = str(uuid.uuid4()), Bank(dedupe)
    path = "/v1/database/retry/call/pay_and_reserve"
    if fault == "server killed after charge":
        c = send(server, (path, json.dumps([run, "first", bank.url])))
        assert bank.charged.wait(30)
        server.kill()
        c.close()
        bank.answer.set()
        server.start()
        server.seats(run)
    else:
        first = threading.Thread(target=server.http, args=("POST", path, json.dumps([run, "first", bank.url])))
        first.start()
        assert bank.charged.wait(30)
        threading.Timer(0.5, bank.answer.set).start()
    status, body = server.http("POST", path, json.dumps([run, "retry", bank.url]))
    if fault != "server killed after charge":
        first.join()
    out = {"reply": f"{status} {body}", "seats": len(server.seats(run)), "charges": len(bank.charges)}
    bank.shutdown()
    bank.server_close()
    return out


def repeat(n, f, *args):
    seen = Counter(json.dumps(f(*args)) for _ in range(n))
    return [json.loads(k) | {"runs": v} for k, v in sorted(seen.items())]


if __name__ == "__main__":
    mp.set_start_method("fork")
    a = argparse.ArgumentParser()
    a.add_argument("--server", required=True)
    a.add_argument("--module", required=True)
    a.add_argument("--repeats", type=int, default=20)
    a.add_argument("--out", type=Path, default=Path("spacetimedb.json"))
    a.add_argument("--skip-payment", action="store_true", help="for a server that refuses 127.0.0.1")
    a = a.parse_args()
    version = subprocess.run([a.server, "--version"], capture_output=True, text=True, check=True).stdout
    server, res = Server(a.server, a.module), {"version": version.strip(), "repeats": a.repeats}
    res |= {"booking": [], "payment": []}
    try:
        for fault in FAULTS:
            for design in DESIGNS:
                for cap in (1, 2):
                    got = repeat(a.repeats, trial, server, design, cap, fault)
                    res["booking"].append({"fault": fault, "design": design, "cap": cap, "seen": got})
                    print(fault, "|", design, "|", cap, "|", got, flush=True)
        res["crash_inside_call"] = repeat(a.repeats, rolled_back, server)
        print("crash inside call", res["crash_inside_call"], flush=True)
        for confirmed in ("true", "false"):
            res["killed_after_yes_confirmed_" + confirmed] = got = repeat(10 * a.repeats, early_reply, server, confirmed)
            print("killed after yes, confirmed =", confirmed, got, flush=True)
        for fault in () if a.skip_payment else ("server killed after charge", "second call during charge"):
            for dedupe in (False, True):
                got = repeat(a.repeats, payment, server, dedupe, fault)
                res["payment"].append({"fault": fault, "bank_checks_order": dedupe, "seen": got})
                print("payment |", fault, "| bank checks order:", dedupe, "|", got, flush=True)
    finally:
        server.kill()
        shutil.rmtree(server.dir)
    a.out.write_text(json.dumps(res, indent=2) + "\n")
