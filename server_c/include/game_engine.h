/** Phase 2 module contract. Owner: B - Nguyen Duc Hoang. See PLAN.md section 3.2. */
#ifndef GAME_ENGINE_H
#define GAME_ENGINE_H

#include "protocol.h"

void engine_init_board(ProtocolBoardState *board);
bool engine_can_drop(const ProtocolBoardState *board, int col);
bool engine_drop_piece(ProtocolBoardState *board, int col, PieceColor color, int *out_row);
bool engine_check_win(const ProtocolBoardState *board, int last_row, int last_col, PieceColor color);
bool engine_is_board_full(const ProtocolBoardState *board);
void engine_board_to_strings(const ProtocolBoardState *board, char out_rows[BOARD_ROWS][BOARD_COLS + 1]);

#endif
