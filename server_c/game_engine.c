#include "game_engine.h"

void engine_init_board(ProtocolBoardState *board) {
    if (!board) return;
    memset(board, 0, sizeof(*board));
    board->current_turn = PIECE_RED;
}

bool engine_can_drop(const ProtocolBoardState *board, int col) {
    return board && col >= 0 && col < BOARD_COLS &&
           board->grid[BOARD_ROWS - 1][col] == PIECE_NONE;
}

bool engine_drop_piece(ProtocolBoardState *board, int col, PieceColor color, int *out_row) {
    if ((color != PIECE_RED && color != PIECE_YELLOW) || !engine_can_drop(board, col)) return false;
    for (int row = 0; row < BOARD_ROWS; ++row) {
        if (board->grid[row][col] == PIECE_NONE) {
            board->grid[row][col] = color;
            board->current_turn = protocol_opposite_color(color);
            if (out_row) *out_row = row;
            return true;
        }
    }
    return false;
}

bool engine_check_win(const ProtocolBoardState *board, int row, int col, PieceColor color) {
    static const int dirs[4][2] = {{0,1}, {1,0}, {1,1}, {1,-1}};
    if (!board || row < 0 || row >= BOARD_ROWS || col < 0 || col >= BOARD_COLS ||
        (color != PIECE_RED && color != PIECE_YELLOW) || board->grid[row][col] != color) return false;
    for (int d = 0; d < 4; ++d) {
        int count = 1;
        for (int sign = -1; sign <= 1; sign += 2) {
            for (int step = 1; step < 4; ++step) {
                int r = row + sign * step * dirs[d][0];
                int c = col + sign * step * dirs[d][1];
                if (r < 0 || r >= BOARD_ROWS || c < 0 || c >= BOARD_COLS || board->grid[r][c] != color) break;
                ++count;
            }
        }
        if (count >= 4) return true;
    }
    return false;
}

bool engine_is_board_full(const ProtocolBoardState *board) {
    if (!board) return false;
    for (int c = 0; c < BOARD_COLS; ++c) if (engine_can_drop(board, c)) return false;
    return true;
}

void engine_board_to_strings(const ProtocolBoardState *board, char out_rows[BOARD_ROWS][BOARD_COLS + 1]) {
    if (!board || !out_rows) return;
    for (int r = 0; r < BOARD_ROWS; ++r) {
        for (int c = 0; c < BOARD_COLS; ++c)
            out_rows[r][c] = protocol_piece_to_char(board->grid[BOARD_ROWS - 1 - r][c]);
        out_rows[r][BOARD_COLS] = '\0';
    }
}
