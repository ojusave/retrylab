//! One seat order, booked four ways. `run` separates trials that share a database.
use spacetimedb::{procedure, reducer, table, ProcedureContext, ReducerContext, Table, TimeDuration, Timestamp};

#[table(accessor = booking, public)]
pub struct Booking {
    #[primary_key]
    #[auto_inc]
    id: u64,
    #[index(btree)]
    run: String,
    intent: String,
    attempt: String,
}

/// A request key that is forgotten after `ttl_ms`, as in the paper.
#[table(accessor = request_key, public)]
pub struct RequestKey {
    #[primary_key]
    key: String,
    expires: Timestamp,
}

/// One row per order, kept for as long as the booking.
#[table(accessor = intent_row, public)]
pub struct IntentRow {
    #[primary_key]
    intent: String,
}

fn insert(ctx: &ReducerContext, run: &str, cap: u64, intent: &str, attempt: &str) -> bool {
    if ctx.db.booking().run().filter(run).count() as u64 >= cap {
        return false;
    }
    ctx.db.booking().insert(Booking {
        id: 0,
        run: run.into(),
        intent: intent.into(),
        attempt: attempt.into(),
    });
    true
}

fn reply(booked: bool) -> Result<(), String> {
    if booked { Ok(()) } else { Err("full".into()) }
}

/// No check at all: what SpacetimeDB does by itself.
#[reducer]
pub fn reserve_plain(ctx: &ReducerContext, run: String, cap: u64, attempt: String, crash: bool) -> Result<(), String> {
    let booked = insert(ctx, &run, cap, &run, &attempt);
    if crash {
        panic!("after insert");
    }
    reply(booked)
}

/// Request key with an expiry, saved in the same transaction as the booking.
#[reducer]
pub fn reserve_key(ctx: &ReducerContext, run: String, cap: u64, attempt: String, ttl_ms: i64) -> Result<(), String> {
    if let Some(old) = ctx.db.request_key().key().find(&run) {
        if old.expires > ctx.timestamp {
            return Ok(());
        }
        ctx.db.request_key().key().delete(&run);
    }
    if !insert(ctx, &run, cap, &run, &attempt) {
        return reply(false);
    }
    ctx.db.request_key().insert(RequestKey {
        key: run,
        expires: ctx.timestamp + TimeDuration::from_micros(ttl_ms * 1000),
    });
    Ok(())
}

/// The paper's fix: look up the order in the transaction that books it.
#[reducer]
pub fn reserve_intent(ctx: &ReducerContext, run: String, cap: u64, attempt: String) -> Result<(), String> {
    if ctx.db.intent_row().intent().find(&run).is_some() {
        return Ok(());
    }
    if !insert(ctx, &run, cap, &run, &attempt) {
        return reply(false);
    }
    ctx.db.intent_row().insert(IntentRow { intent: run });
    Ok(())
}

/// Same check, but the money moves in another system.
#[procedure]
pub fn pay_and_reserve(ctx: &mut ProcedureContext, run: String, attempt: String, url: String) -> String {
    if ctx.with_tx(|tx| tx.db.intent_row().intent().find(&run).is_some()) {
        return "booked".into();
    }
    if let Err(e) = ctx.http.get(format!("{url}/{run}/{attempt}")) {
        return format!("payment error: {e}");
    }
    let booked = ctx.with_tx(|tx| {
        if tx.db.intent_row().intent().find(&run).is_some() {
            return true;
        }
        tx.db.booking().insert(Booking { id: 0, run: run.clone(), intent: run.clone(), attempt: attempt.clone() });
        tx.db.intent_row().insert(IntentRow { intent: run.clone() });
        true
    });
    if booked { "booked".into() } else { "full".into() }
}
