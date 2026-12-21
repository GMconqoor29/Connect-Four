# Issue #12 client validation

The client implementation of ELO search and pause/resume is ready for integration with a server that follows `protocol_ndjson.md`. This checkout does not yet contain a complete C match module or database module, so live server and PostgreSQL validation remains pending.

## Implemented

- `FIND_MATCH` / `CANCEL_MATCH` lobby controls, search banner, conflicting action guards, and stale reply handling after `GAME_START` or session reset.
- Pause offer, accept, decline, resume, and server-event handling on the board; 60-second overlay driven by the local monotonic clock. The server's `RESUMED` event controls unlocking.
- Turn countdown using a monotonic deadline, preserving the remaining duration across pause/resume. The server remains authoritative for TIMEOUT.

## Checks run

- `python -m unittest discover -s tests_integration -p 'test_issue12_*.py' -v`: 7 passed. CustomTkinter emitted delayed `after` warnings while test windows were destroyed.
- `python -m unittest discover -s client_python/tests -p 'test_week2_lobby.py' -q`: 7 passed.
- `python -m unittest discover -s client_python/tests -p 'test_week3_board.py' -q`: 10 passed.
- `python -m compileall -q client_python` and `git diff --check`: passed.
- Full legacy client suite: 40 tests, 1 error in `test_week4_mvp.Week4MvpIntegrationTests.test_draw_offer_decline_move_cancel_and_accept`. The test calls `wait_for_reply(DRAW_ACCEPT)` but ignores that helper's `interleaved` events; it then waits again for `GAME_OVER`, which may already have been consumed. The same error occurred when `test_week4_mvp.py` ran alone. No mock server or network code was changed for this issue.

## Remaining integration checks

- Two real clients: match, cancel, and race between cancel response and `GAME_START`.
- PvP pause offer/accept/decline, Bot auto-pause, manual and automatic resume, TIMEOUT accounting, disconnect/game-over during pause.
- Capture GUI screenshots for the PR once the complete server and DB are available.
