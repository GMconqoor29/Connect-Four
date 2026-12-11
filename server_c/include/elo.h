/** Phase 2 module contract. Owner: B - Nguyen Duc Hoang. See PLAN.md section 3.2. */
#ifndef ELO_H
#define ELO_H

#include "protocol.h"

double elo_expected(int my_elo, int opp_elo);
void elo_compute_pvp(int red_elo, int yellow_elo, PieceColor winner_piece,
                     int *out_red_delta, int *out_yellow_delta);
int elo_compute_bot(int player_elo, int bot_elo, GameResult player_result);

#endif
