<h1 align="center">RetryLab</h1>
<p align="center"><b>After a timeout, can a successful retry prove that a booking happened exactly once?</b></p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.12" /></a>
  <a href="https://sqlite.org/"><img src="https://img.shields.io/badge/SQLite-3.55.0-003B57?style=flat-square&amp;logo=sqlite&amp;logoColor=white" alt="SQLite 3.55.0" /></a>
  <a href="https://duckdb.org/"><img src="https://img.shields.io/badge/DuckDB-2.0.1-222222?style=flat-square&amp;logo=duckdb&amp;logoColor=FFF000" alt="DuckDB 2.0.1" /></a>
  <a href="results/replay.json"><img src="https://img.shields.io/badge/SQL_histories-1%2C930-14665A?style=flat-square" alt="1,930 recorded histories" /></a>
</p>

<p align="center">
  <a href="https://ojusave.github.io/retrylab/"><b>Try the demo</b></a> ·
  <a href="#run-locally">Run locally</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#reproduce-the-experiments">Reproduce the experiments</a>
</p>

Sam’s agent asks for one seat. The request times out. A second worker uses the same idempotency key and gets **Booked**. In one history, Sam has one seat. In another, the service deletes the saved reply before the original request arrives. It treats that late request as new and books a second seat.

RetryLab lets you choose what the caller can see. Compare the two histories, write a decision rule and find the first case that breaks it.

<p align="center">
  <a href="https://ojusave.github.io/retrylab/#receipt"><img src="docs/receipt.png" alt="A timeline of two histories. The row of answers the app sees is the same for both. In case B the first request arrives later and books a second seat." width="960" /></a>
</p>
<p align="center"><em>Five early checks give identical answers in 57 histories. Of those, 52 end with one booking and five end with two.</em></p>

## Run locally

Open [the live demo](https://ojusave.github.io/retrylab/) or clone the repository and open `docs/index.html` in a browser. **Story** shows the problem in four pictures, **Explore** has every case and **Real tests** has the library runs. The page works offline with recorded SQL results. No API keys, database server or package install required.

```sh
git clone https://github.com/ojusave/retrylab.git
cd retrylab
python3 src/test_lab.py -v
```

The last command runs the SQLite checks, including a replay of all 1,930 cases, with the Python standard library.

## How it works

The service saves a receipt under the request key in the same transaction as the booking. A repeated key returns the saved answer while the receipt exists. Deleting a receipt leaves the booking intact.

| Step | History A | History B |
| --- | --- | --- |
| First attempt | Lost | Delayed |
| Lookup | Empty | Empty |
| Retry with the original key | Books one seat | Books one seat |
| Inspection | One seat and a saved reply | One seat and a saved reply |
| Receipt removed | No further delivery | Original arrives and books again |
| Final count for the same instruction | **1** | **2** |

1. Open the [example](https://ojusave.github.io/retrylab/#receipt). Two seats are left and **Retry with** is set to **ID forgotten later**. Five early checks leave 57 of 167 successful histories indistinguishable. Of those 57, 52 end with one seat and five end with two.
2. Under **Write a rule**, answer **1** for the group of 57 and choose **Test** to see where it fails. Then choose **Safest rule**. A rule that never guesses wrong here can answer 110 cases and must defer on 57.
3. Choose **Reset**, then **ID forgotten later**. Tick only **First request** under **Later**. Then also tick it under **After retry**. The original might have booked before the retry or after inspection. Checking only at the end leaves 79 cases ambiguous. Checking at both times resolves all 167 successful retries in this setting.
4. Change **Retry with** to **Same ID**. All 167 successful retries now produce one booking. **Download** saves them as JSON.
5. Open **Real tests**. The same gap appears in a real library. A worker dies with its write in flight, the retry says Booked, and the first write lands afterwards.

## What the numbers mean

Each policy runs through the same 193 possible event orders at each capacity. These are counts of constructed cases, not estimates of real failure rates. The table includes all responses with two seats available.

| Policy | Zero bookings | One booking | Two bookings |
| --- | ---: | ---: | ---: |
| Send a new key | 26 | 129 | 38 |
| Reuse a retained key | 26 | 167 | 0 |
| Delete before retry | 26 | 145 | 22 |
| Delete after inspection | 26 | 162 | 5 |
| Skip the retry | 69 | 124 | 0 |

The target is the number of bookings for Sam’s original instruction. A second purchase for a different purpose belongs to a separate instruction.

- **Event order.** Lookup (L), retry decision (R) and inspection (Q) always occur in that order. The original attempt (O), a competing customer (P) and Sam’s other purchase (S) may each appear once or be absent. The initial snapshot predates all writes.
- **Evidence.** For a fixed policy, capacity and reply, group histories by identical readings. A group is ambiguous when its members have different final counts. The solver searches eight possible checks. The tests independently check all 256 subsets in each of the 18 response classes.
- **Scope.** Writes are serialized, bookings are append-only and delivery faults are simulated. Settlement means no outstanding write can arrive later. A timer alone cannot certify that. A real service may expose neither that guarantee nor the identity of the attempt that inserted a row.

## Architecture

The Python scripts generate the evidence. The browser groups the recorded histories by the checks you select. If two histories in a group have different final counts, the caller needs more evidence to give an exact answer.

```mermaid
flowchart TD
    S["193 event orders × 2 capacities × 5 policies"] --> L["SQLite"]
    S --> D["DuckDB"]
    S --> M["Python model"]
    L --> V["Compare each row"]
    D --> V
    M --> V
    V --> R["Recorded results"]
    R --> B["Offline explorer"]
    B --> P["Compare histories"]
    B --> T["Test a decision rule"]
```

| Start here | What to inspect |
| --- | --- |
| [SQL replay and Python model](src/lab.py) | Generate event orders and compare outcomes on both engines. |
| [Receipt timing tests](src/test_late.py) | Pair the same histories before and after changing how long receipts survive. |
| [Browser controls](src/template.html) | Select evidence, score a rule and export the cases. |
| [Recorded histories](results/replay.json) | Inspect the event order, observed readings and final rows for each case. |
| [Result verification](src/verify.py) | Compare a fresh run with the recorded evidence. |

## Reproduce the experiments

Use Python 3.12 from the repository root. The tests use disposable databases. No API keys or cloud accounts are needed.

For a quick SQLite check using only the Python standard library, run `python3 src/test_lab.py -v`.

For both engines and the additional experiments, run the following in a Unix shell with Python assertions enabled.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s src -v
python src/lab.py --engines SQLite DuckDB --out local-main.json
python src/stress.py --engines SQLite DuckDB --out local-challenge.json
python src/adapter.py --out local-adapter.json
python src/transfer.py
python src/ablation.py > local-ablation.txt
diff -u results/ablation.txt local-ablation.txt
python src/verify.py
```

The verifier compares locally generated rows, digests and decisions with the [recorded results](results/), ignoring engine version labels. The recorded runs used SQLite 3.55.0 and DuckDB 2.0.1. Both engines use the same application code, so agreement is a consistency check.

### Five ways to challenge the model

- [Another purchase](src/transfer.py). Insert a second unrelated purchase by Sam (T) into each original order. Across the 538 successful retries in 1,264 new orders, a rule based on the final account total minus the known separate purchase overcounts 163 times. When the receipt is deleted after inspection, the same rule is wrong in 345 of 888 successful retries. Comparing the original attempt at inspection and after settlement stays correct.
- [Separate storage](src/adapter.py). Run the Powertools for AWS Lambda Python decorator locally with an in-memory store and a separate SQL transaction. Compare four interruption points with and without an application-level uniqueness check. This tests the transaction boundary in a single-worker simulation. No AWS service or live payment system is involved.
- [Killed worker](src/crash.py). Run the same decorator with its DynamoDB storage class against a local emulator. Kill or pause the first worker, then retry before or after its in-progress record expires. Each of the 96 cases was run 20 times with identical results.
- [SpacetimeDB](src/spacetime.py). Save the request key in the same transaction as the booking on a real SpacetimeDB server, then lose replies, kill clients and the server, delay requests and send ten calls at once. Results are [below](#spacetimedb).
- [PostgreSQL and MariaDB](src/servers.py). Repeat those faults where bookings can overlap, and ask PostgreSQL what became of a commit whose reply was lost. Results are [below](#postgresql-and-mariadb).

#### Killed worker

| Two seats, no intent check | Retry before the record expires | Retry after it expires |
| --- | --- | --- |
| Finished, reply lost | Booked, 1 seat | Booked, 1 seat |
| Exception after commit | Booked, **2 seats** | Booked, **2 seats** |
| Killed before SQL | In progress, 0 seats | Booked, 1 seat |
| Killed after commit | In progress, 1 seat | Booked, **2 seats** |
| Killed, write in flight | In progress, 0 then 1 | Booked, 1 then **2 seats** |
| Paused before SQL | In progress, 0 then 1 | Booked, 1 then **2 seats** |

With a unique intent and a lookup inside the booking transaction, no case ends with two seats. These runs show what can happen, not how often.

The recorded results are checked by `src/test_crash.py`. To record them again on Linux (about seven minutes on two cores):

```sh
python -m pip install -r requirements-crash.txt
python src/crash.py --repeats 20 --out results/crash.json
```

#### SpacetimeDB

Every call here is one server transaction, so the saved key can never disagree with the booking. It still protects Sam only while it exists. There are seven interruptions, two capacities and 20 runs of each, which gives 280 runs per rule.

| What the booking transaction checks | Runs that ended with two seats |
| --- | ---: |
| Nothing | 120 of 280 |
| A request key kept for 500 ms | 100 of 280 |
| A request key kept for 60 s | 0 of 280 |
| Whether Sam's order already has a seat | 0 of 280 |

If the call also charges a card through another service, the card was charged twice in all 40 runs, and once in all 40 when that service checked the order too.

Calls used the default setting, which waits until the booking is durable before replying. Killing the server right after that reply lost nothing in 200 runs. With `confirmed=false` the server may reply earlier, as [its documentation](https://spacetimedb.com/docs/http/database/) says, and a few of 200 bookings it had confirmed were lost. Exact counts are in [the results](results/spacetimedb.json).

`src/test_spacetime.py` checks the recorded results without a server. To record them again on Linux:

```sh
sh src/spacetime_module/build_server.sh "$HOME/stdb"
(cd src/spacetime_module && cargo build --release --target wasm32-unknown-unknown)
python src/spacetime.py --repeats 20 --out results/spacetimedb.json \
  --server "$HOME/stdb/spacetimedb/target/debug/spacetimedb-standalone" \
  --module src/spacetime_module/target/wasm32-unknown-unknown/release/retry_test.wasm
```

The server is SpacetimeDB 2.19.1, built from source in debug mode. The JavaScript engine is replaced by a stub because this WebAssembly module never uses it. Calls go over its HTTP API. The official release, the client SDKs and multi-server setups were not tested.

#### PostgreSQL and MariaDB

With one retry at a time, both databases behave like SpacetimeDB. The difference shows when ten calls for the same order arrive together at the default isolation level. The table counts runs where one order got more than one seat.

| What the booking transaction does | PostgreSQL 16.16 | MariaDB 10.11.14 |
| --- | ---: | ---: |
| Nothing | 382 of 400 | 300 of 400 |
| Looks for the order, then inserts | 386 of 400 | 224 of 400 |
| The same, at serializable isolation, retrying aborted calls | 0 of 400 | 0 of 400 |
| Looks for the order, with a unique order ID | 0 of 400 | 0 of 400 |
| The same, after locking the show’s row | 0 of 400 | 0 of 400 |

A unique order ID stops every duplicate. It does not stop every wrong reply. With one seat left, 22 of 200 PostgreSQL runs told a caller the show was full although the order already held that seat. Locking the show’s row first removed that.

**Asking PostgreSQL.** A client that saved its transaction ID can call `pg_xact_status` after a lost commit reply. Each case ran 20 times with the same result.

| What happened | First answer | Later answer | Booking exists |
| --- | --- | --- | --- |
| Server killed after the commit | committed | committed | Yes |
| Commit still on its way | in progress | committed | Yes, later |
| Server killed before the commit, after another customer’s commit | aborted | aborted | No |
| Server killed before the commit | error, ID is in the future | **committed** | **No** |

In the last row the server had not saved the ID to disk. After recovery it gave the same ID to another customer, so the answer is about that customer’s transaction. This is a [known gap](https://www.postgresql.org/message-id/CAMsr+YHPZetkB0OeBsBu76+Km=Mb4SEbP1=-jJ6fF9MGSYn8mw@mail.gmail.com), also [reproduced by Chris van Eijk](https://now-next.nl/en/insights/postgresql-server-closed-the-connection-unexpectedly/).

`src/test_servers.py` checks the recorded results without a server. To record them again on Linux with both servers installed:

```sh
python -m pip install -r requirements-servers.txt
python src/servers.py --repeats 20 --out results/servers.json
```

### Evidence totals

`python src/evidence.py` prints the totals behind the comparison of single checks.

### Rebuild and test the browser demo

`python src/build.py` embeds the checked-in data in [docs/index.html](docs/index.html). Run it after changing [the template](src/template.html) or the recorded results. The browser never sends the experiment data to a server.

```sh
python -m pip install playwright==1.62.0
python -m playwright install chromium
python src/check_ui.py
```

Set `CHROMIUM_BIN` to use an existing Chromium executable. The browser check exercises all 18 response classes, the four story pictures, links to a case, rule scoring, JSON exports, both library experiments and the timeline at four screen widths. The page embeds the [Geist](https://github.com/vercel/geist-font) typefaces under the [SIL Open Font License](src/fonts/OFL.txt), so it still works offline.
