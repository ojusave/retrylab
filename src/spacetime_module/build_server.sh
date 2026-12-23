#!/bin/sh
# Build the exact server used in the paper: SpacetimeDB 2.19.1 without its JavaScript engine.
# Usage: sh build_server.sh WORKDIR    (needs git, a C compiler and Rust 1.97 or later)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1" && cd "$1"
git init -q spacetimedb && cd spacetimedb
git fetch -q --depth 1 https://github.com/clockworklabs/SpacetimeDB.git 5c35bf8d33ec8566dab439035e1adacbd672d089
git checkout -q FETCH_HEAD
cp "$here/v8_stub.rs" crates/core/src/host/v8/mod.rs
sed -i '/^v8.workspace = true/d' crates/core/Cargo.toml
sed -i 's/path_seg.format_into(&mut core::fmt::NumBuffer::new())/path_seg.to_string()/' crates/paths/src/utils.rs
# The feature lets a procedure call the local payment stand-in. An ordinary build refuses 127.0.0.1.
CARGO_PROFILE_DEV_DEBUG=0 cargo build -p spacetimedb-standalone \
  --features allow_loopback_http_for_tests --ignore-rust-version
echo "$PWD/target/debug/spacetimedb-standalone"
