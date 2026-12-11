# Repository Guidelines

## Project Structure & Module Organization

This repository contains a two-part Connect Four application. `server_c/` holds the C server (`src/` for `.c` sources, `include/` for `.h` headers including shared `protocol.h`, `tests/` for unit tests, and `Makefile`); server modules are assigned by the plan to members A and B. `database/` contains the PostgreSQL schema and a safe configuration example. `client_python/` holds the Python GUI, networking client, mock server, and replay modules (member C). `docs/` contains requirements, reports, and diagrams, while `scripts/` holds demo and report-generation scripts. `PLAN.md` describes architecture and ownership. `protocol_ndjson.md` is the authoritative wire specification; the English document is its translation.

## Build, Test, and Development Commands

Run server commands from `server_c/` on Ubuntu/Debian with GCC and PostgreSQL development libraries installed:

- `make check-protocol` checks `protocol.h` syntax.
- `make` builds `connect4_server` once server source files are added.
- `make clean` removes generated build files.
- `make test` runs header syntax checks and unit tests in `server_c/tests/`.

See `README.md` for PostgreSQL setup, running the Python client, and a sample manual session using `nc localhost 5000`. Install the client dependency with `pip install -r client_python/requirements.txt`.

## Coding Style & Naming Conventions

Follow the existing C11 build flags (`-Wall -Wextra`) and keep code warning-clean. Use `.c`/`.h` pairs for server modules, descriptive `snake_case` file and function names, and protocol message/field names exactly as specified. Python modules use `snake_case`; keep UI work on the main thread and network I/O on the dedicated client thread, passing messages through `queue.Queue` as planned. Avoid committing generated binaries, build output, virtual environments, or local database credentials.

## Testing Guidelines

No test suite is present yet. Add focused tests alongside the owning module when implementing features, and exercise client/server behavior against the protocol examples and edge cases in `protocol_ndjson.md`. Do not treat a successful protocol-header check as a substitute for integration testing.

## Commit & Pull Request Guidelines

Recent history uses short conventional-style subjects such as `feat: update protocol` and `feat:update docs`; prefer `type: concise imperative summary` (for example, `fix: handle fragmented NDJSON input`). PRs should summarize behavior and affected modules, identify protocol changes, list commands run, and include GUI screenshots for visible client changes. Assign changes to the file owner listed in `PLAN.md`; coordinate shared protocol edits with the group.

## Security & Configuration

Never commit `database/db_config.env` or real credentials. Start from `database/db_config.env.example`. Use parameterized PostgreSQL queries (`PQexecParams`) and keep message framing and validation consistent with the protocol specification.
