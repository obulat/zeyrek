#!/bin/sh
# Builds the WebAssembly module and its JavaScript bindings into pkg/. Needs the
# wasm32-unknown-unknown target and wasm-bindgen-cli of the version in Cargo.lock.
set -eu
cd "$(dirname "$0")"
cargo build --locked --release -p zeyrek-wasm --target wasm32-unknown-unknown
wasm-bindgen --target web --out-dir pkg \
    ../target/wasm32-unknown-unknown/release/zeyrek_wasm.wasm
