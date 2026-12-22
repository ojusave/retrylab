# RetryLab

Sam asks an agent to book one seat. The call times out. A second worker retries with the same key and gets **Booked**. Can the worker promise Sam exactly one seat?

**[Try the same-key example](https://ojusave.github.io/retrylab/#receipt)** · [Explore all five retry policies](https://ojusave.github.io/retrylab/) · [Reproduce the experiments](#reproduce-the-experiments)

RetryLab replays 1,930 database histories. Pick what the caller can observe, compare two histories that agree on those observations, and test a rule that predicts the final booking count. Everything runs in the browser using recorded local SQL results. You can also open [docs/index.html](docs/index.html) directly after cloning.

[![Two timelines show identical readings at inspection. The delayed original adds a second seat in history B.](docs/receipt.png)](https://ojusave.github.io/retrylab/#receipt)

## Try to distinguish two outcomes

The service saves a receipt under the request key in the same transaction as the booking. A repeated key returns the saved answer while the receipt exists. Deleting a receipt leaves the booking intact.

| Step | History A | History B |
| --- | --- | --- |
| First attempt | Lost | Delayed |
| Lookup | Empty | Empty |
| Retry with the original key | Books one seat | Books one seat |
| Inspection | One seat and a saved reply | One seat and a saved reply |
| Receipt removed | No further delivery | Original arrives and books again |
| Final count for the same instruction | **1** | **2** |

1. Open the [example](https://ojusave.github.io/retrylab/#receipt). With two seats available and **Delete after inspection** selected, five early checks leave 57 of 167 successful histories indistinguishable. Of those 57, 52 end with one seat and five end with two.
2. Open **Test a rule**. Predict one seat for that group. Inspect the first wrong answer, then choose **Show safest exact answers**. A rule that never guesses wrong here can answer 110 cases and must defer on 57.
3. Compare **Final only** with **At inspection + final**. The original might have booked before the retry or after inspection. A single final indicator cannot tell you which. Comparing both readings resolves every successful retry in this setting.
4. Switch to **Reuse a retained key**. All 167 successful retries now produce one booking. Export the evidence to inspect the histories as JSON.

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

### Two ways to challenge the model

- [Another purchase](src/transfer.py). Insert a second unrelated purchase by Sam (T) into each original order. Across the 538 successful retries in 1,264 new orders, a rule based on the final account total minus the known separate purchase overcounts 163 times.
- [Separate storage](src/adapter.py). Run the Powertools for AWS Lambda Python decorator locally with an in-memory store and a separate SQL transaction. Compare four interruption points with and without an application-level uniqueness check. This tests the transaction boundary in a single-worker simulation. No AWS service or live payment system is involved.

### Rebuild and test the browser demo

`python src/build.py` embeds the checked-in data in [docs/index.html](docs/index.html). Run it after changing [the template](src/template.html) or the recorded results. The browser never sends the experiment data to a server.

```sh
python -m pip install playwright==1.62.0
python -m playwright install chromium
python src/check_ui.py
```

Set `CHROMIUM_BIN` to use an existing Chromium executable. The browser check exercises all 18 response classes, the same-key example, rule scoring, JSON exports, storage settings and mobile layout.
