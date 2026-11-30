#include "elo.h"
#include <math.h>

double elo_expected(int my_elo, int opp_elo) {
    return 1.0 / (1.0 + pow(10.0, ((double)opp_elo - my_elo) / 400.0));
}

void elo_compute_pvp(int red_elo, int yellow_elo, PieceColor winner_piece,
                     int *out_red_delta, int *out_yellow_delta) {
    double score = winner_piece == PIECE_RED ? 1.0 : winner_piece == PIECE_YELLOW ? 0.0 : 0.5;
    int delta = (int)lround(32.0 * (score - elo_expected(red_elo, yellow_elo)));
    if (out_red_delta) *out_red_delta = delta;
    if (out_yellow_delta) *out_yellow_delta = -delta;
}

int elo_compute_bot(int player_elo, int bot_elo, GameResult player_result) {
    if (player_result != GAME_RESULT_WIN && player_result != GAME_RESULT_LOSS &&
        player_result != GAME_RESULT_DRAW) return 0;
    double score = player_result == GAME_RESULT_WIN ? 1.0 : player_result == GAME_RESULT_LOSS ? 0.0 : 0.5;
    int delta = (int)lround(32.0 * (score - elo_expected(player_elo, bot_elo)));
    return delta > 0 ? delta : 0;
}
