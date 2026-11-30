#include "game_engine.h"
#include "elo.h"
#include <stdio.h>

int main(void) {
    ProtocolBoardState b;
    int moves[] = {0, 6, 1, 6, 2, 5, 3};
    int row = -1;
    engine_init_board(&b);
    puts("C ENGINE DEMO: columns 0, 6, 1, 6, 2, 5, 3");
    for (unsigned i = 0; i < sizeof(moves)/sizeof(moves[0]); ++i) {
        PieceColor piece = b.current_turn;
        if (!engine_drop_piece(&b, moves[i], piece, &row)) return 1;
        printf("Move %u: %s col=%d row=%d\n", i+1, protocol_color_to_str(piece), moves[i], row);
    }
    char rows[BOARD_ROWS][BOARD_COLS+1];
    engine_board_to_strings(&b, rows);
    for (int i = 0; i < BOARD_ROWS; ++i) printf("  %s\n", rows[i]);
    puts("  0123456");
    if (!engine_check_win(&b, row, 3, PIECE_RED)) return 2;
    puts("WINNER: RED (CONNECT4)");
    int red, yellow;
    elo_compute_pvp(1200, 1200, PIECE_RED, &red, &yellow);
    printf("PvP ELO 1200 vs 1200: RED %+d => %d, YELLOW %+d => %d\n", red, 1200+red, yellow, 1200+yellow);
    printf("Human loses to HARD Bot (1600): delta=%d\n", elo_compute_bot(1200,1600,GAME_RESULT_LOSS));
    return 0;
}
