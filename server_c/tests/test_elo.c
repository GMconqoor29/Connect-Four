#include "elo.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>

int main(void) {
    int r, y;
    assert(fabs(elo_expected(1200,1200) - .5) < 1e-9);
    elo_compute_pvp(1200,1200,PIECE_RED,&r,&y); assert(r == 16 && y == -16);
    elo_compute_pvp(1200,1200,PIECE_NONE,&r,&y); assert(r == 0 && y == 0);
    elo_compute_pvp(800,1600,PIECE_RED,&r,&y); assert(r == 32 && y == -32);
    elo_compute_pvp(1600,800,PIECE_YELLOW,&r,&y); assert(r == -32 && y == 32);
    assert(elo_compute_bot(1200,1600,GAME_RESULT_LOSS) == 0);
    assert(elo_compute_bot(1200,1600,GAME_RESULT_WIN) == 29);
    assert(elo_compute_bot(1200,1600,GAME_RESULT_DRAW) == 13);
    puts("ELO: equal ratings, upset, conservation, protected Bot ratings PASS");
    return 0;
}
