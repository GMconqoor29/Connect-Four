#include "game_engine.h"
#include <assert.h>
#include <stdio.h>

int main(void) {
    ProtocolBoardState b;
    int row;
    engine_init_board(&b);
    assert(!engine_can_drop(&b, -1) && !engine_can_drop(&b, 7));
    assert(!engine_drop_piece(&b, 0, PIECE_NONE, &row));
    for (int c = 0; c < 4; ++c) {
        assert(engine_drop_piece(&b, c, PIECE_RED, &row) && row == 0);
        assert(engine_check_win(&b, row, c, PIECE_RED) == (c == 3));
    }
    char rows[BOARD_ROWS][BOARD_COLS + 1];
    engine_board_to_strings(&b, rows);
    assert(strcmp(rows[0], ".......") == 0 && strcmp(rows[5], "RRRR...") == 0);
    engine_init_board(&b);
    for (int r = 0; r < 6; ++r) assert(engine_drop_piece(&b, 6, PIECE_YELLOW, &row) && row == r);
    assert(engine_check_win(&b, 3, 6, PIECE_YELLOW));
    ProtocolBoardState before = b;
    assert(!engine_drop_piece(&b, 6, PIECE_RED, &row));
    assert(memcmp(&b, &before, sizeof(b)) == 0);
    for (int dir = -1; dir <= 1; dir += 2) {
        engine_init_board(&b);
        for (int c = 0; c < 4; ++c) {
            int height = dir == 1 ? c : 3 - c;
            for (int r = 0; r < height; ++r) assert(engine_drop_piece(&b, c, PIECE_YELLOW, &row));
            assert(engine_drop_piece(&b, c, PIECE_RED, &row));
        }
        assert(engine_check_win(&b, dir == 1 ? 3 : 0, 3, PIECE_RED));
    }
    engine_init_board(&b);
    /* Full board with no four-in-a-row in any direction. */
    for (int r = 0; r < 6; ++r) for (int c = 0; c < 7; ++c)
        b.grid[r][c] = ((c + r / 2) % 2) ? PIECE_YELLOW : PIECE_RED;
    assert(engine_is_board_full(&b));
    for (int r = 0; r < 6; ++r) for (int c = 0; c < 7; ++c)
        assert(!engine_check_win(&b, r, c, b.grid[r][c]));
    puts("Engine: horizontal, vertical, both diagonals, full column, draw, SYNC orientation PASS");
    return 0;
}
