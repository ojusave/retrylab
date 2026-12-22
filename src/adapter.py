"""Offline transfer experiment using the actual Powertools decorator and local SQL.
No AWS client, network request, Lambda invocation, or production data.
"""

import json
from importlib.metadata import version
from itertools import product
from pathlib import Path
from types import SimpleNamespace

from aws_lambda_powertools.utilities.idempotency import (
    IdempotencyConfig,
    idempotent_function,
)
from aws_lambda_powertools.utilities.idempotency.exceptions import (
    IdempotencyItemAlreadyExistsError,
    IdempotencyItemNotFoundError,
)
from aws_lambda_powertools.utilities.idempotency.persistence.base import (
    BasePersistenceLayer,
)

from lab import connect


class SingleWorkerStore(BasePersistenceLayer):
    """Process-local adapter: one key, no clock advance or concurrent invocations."""

    def __init__(self):
        super().__init__()
        self.data = {}
        self.events = []

    def _put_record(self, data_record):
        k = data_record.idempotency_key
        if k in self.data:
            self.events.append("hit")
            raise IdempotencyItemAlreadyExistsError(old_data_record=self.data[k])
        self.events.append("start")
        self.data[k] = data_record

    def _get_record(self, idempotency_key):
        if idempotency_key not in self.data:
            raise IdempotencyItemNotFoundError()
        return self.data[idempotency_key]

    def _update_record(self, data_record):
        self.events.append("complete")
        self.data[data_record.idempotency_key] = data_record

    def _delete_record(self, data_record):
        self.events.append("delete")
        del self.data[data_record.idempotency_key]


def case(db, cap, guard, fault, rival):
    db.execute("drop table if exists tickets")
    db.execute(
        "create table tickets(slot integer primary key, intent varchar"
        + (" unique" if guard else "")
        + ")"
    )
    store = SingleWorkerStore()
    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 30000)
    config = IdempotencyConfig(
        event_key_jmespath="request",
        raise_on_no_idempotency_key=True,
        lambda_context=context,
    )

    def count(mine=False):
        return db.execute(
            "select count(*) from tickets" + (" where intent='A'" if mine else "")
        ).fetchone()[0]

    calls = 0

    @idempotent_function(
        data_keyword_argument="payload", config=config, persistence_store=store
    )
    def reserve(payload):
        nonlocal calls
        calls += 1
        if calls == 1 and fault == "before":
            raise TimeoutError("before SQL")
        db.execute("begin")
        if guard and count(True):
            result = "booked"
        elif count() >= cap:
            result = "full"
        else:
            db.execute(f"insert into tickets values ({count() + 1},'A')")
            result = "booked"
        if calls == 1 and fault == "rollback":
            db.execute("rollback")
            raise TimeoutError("rolled back")
        db.execute("commit")
        if calls == 1 and fault == "after_commit":
            raise TimeoutError("after SQL commit")
        return {"reply": result}

    event = {"request": "one-intent"}
    try:
        reserve(payload=event)
    except TimeoutError:
        assert fault != "after_return"
    else:
        # The client's adapter discards the successful return value.
        assert fault == "after_return"
    initial = count(True)
    saved = bool(store.data)
    if rival and count() < cap:
        db.execute(f"insert into tickets values ({count() + 1},'B')")
    retry = reserve(payload=event)["reply"]
    effects = count(True)
    assert initial == int(fault in ("after_commit", "after_return"))
    assert saved == (fault == "after_return")
    assert calls == (1 if saved else 2)
    assert len(store.data) == 1
    return {
        "cap": cap,
        "guard": guard,
        "fault": fault,
        "rival": rival,
        "initial": initial,
        "saved": saved,
        "reply": retry,
        "effects": effects,
        "calls": calls,
        "store": store.events,
    }


def run():
    outputs = {}
    for engine in ["SQLite", "DuckDB"]:
        with connect(engine) as (db, _, v):
            rows = [
                case(db, *args)
                for args in product(
                    [1, 2],
                    [False, True],
                    ["before", "rollback", "after_commit", "after_return"],
                    [False, True],
                )
            ]
            outputs[engine] = {"version": v, "rows": rows}
    assert outputs["SQLite"]["rows"] == outputs["DuckDB"]["rows"]
    return {"powertools": version("aws-lambda-powertools"), "runs": outputs}


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("adapter.json"))
    res = run()
    p.parse_args().out.write_text(json.dumps(res, indent=2) + "\n")
    for r in res["runs"]["SQLite"]["rows"][:4]:
        print(r)
