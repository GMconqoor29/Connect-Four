/** Phase 2 module contract. Owner: B - Nguyen Duc Hoang. See PLAN.md section 3.2. */
#ifndef AI_BOT_H
#define AI_BOT_H

#include "protocol.h"

int bot_choose_move(const ProtocolBoardState *board, PieceColor bot_color, BotDifficulty diff);

#endif
