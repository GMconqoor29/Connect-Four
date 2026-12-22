/**
 * @file test_ai_bot.c
 * @brief Unit tests and HARD timing benchmark for ai_bot.c (Issue #11).
 */
#include "ai_bot.h"
#include "game_engine.h"

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>

static int64_t now_ms(void) {
    struct timespec ts;
    assert(clock_gettime(CLOCK_MONOTONIC, &ts) == 0);
    return (int64_t)ts.tv_sec * 1000LL + (int64_t)ts.tv_nsec / 1000000LL;
}

static void drop(ProtocolBoardState *b, int col, PieceColor c) {
    int row = -1;
    assert(engine_drop_piece(b, col, c, &row));
}

static void test_invalid_and_full_board(void) {
    ProtocolBoardState b;
    engine_init_board(&b);
    assert(bot_choose_move(NULL, PIECE_RED, BOT_DIFFICULTY_EASY) == -1);
    assert(bot_choose_move(&b, PIECE_NONE, BOT_DIFFICULTY_MEDIUM) == -1);

    /* Fill entire 6x7 board with a non-winning alternating pattern */
    for (int r = 0; r < BOARD_ROWS; ++r) {
        for (int c = 0; c < BOARD_COLS; ++c) {
            b.grid[r][c] = ((r + c) % 2 == 0) ? PIECE_RED : PIECE_YELLOW;
        }
    }
    assert(bot_choose_move(&b, PIECE_RED, BOT_DIFFICULTY_EASY) == -1);
    assert(bot_choose_move(&b, PIECE_RED, BOT_DIFFICULTY_MEDIUM) == -1);
    assert(bot_choose_move(&b, PIECE_RED, BOT_DIFFICULTY_HARD) == -1);
}

static void test_immediate_win_all_levels(void) {
    /* Horizontal immediate win at col 3 for YELLOW */
    ProtocolBoardState b;
    engine_init_board(&b);
    drop(&b, 0, PIECE_YELLOW);
    drop(&b, 1, PIECE_YELLOW);
    drop(&b, 2, PIECE_YELLOW);
    drop(&b, 0, PIECE_RED);
    drop(&b, 1, PIECE_RED);

    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        int col = bot_choose_move(&b, PIECE_YELLOW, (BotDifficulty)diff);
        assert(col == 3);
    }

    /* Vertical immediate win at col 5 for RED */
    engine_init_board(&b);
    drop(&b, 5, PIECE_RED);
    drop(&b, 5, PIECE_RED);
    drop(&b, 5, PIECE_RED);
    drop(&b, 2, PIECE_YELLOW);
    drop(&b, 3, PIECE_YELLOW);

    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        int col = bot_choose_move(&b, PIECE_RED, (BotDifficulty)diff);
        assert(col == 5);
    }

    /* Diagonal immediate win at col 3 for RED */
    engine_init_board(&b);
    drop(&b, 0, PIECE_RED);
    drop(&b, 1, PIECE_YELLOW); drop(&b, 1, PIECE_RED);
    drop(&b, 2, PIECE_YELLOW); drop(&b, 2, PIECE_YELLOW); drop(&b, 2, PIECE_RED);
    drop(&b, 3, PIECE_YELLOW); drop(&b, 3, PIECE_YELLOW); drop(&b, 3, PIECE_YELLOW);

    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        int col = bot_choose_move(&b, PIECE_RED, (BotDifficulty)diff);
        assert(col == 3);
    }
}

static void test_immediate_block_all_levels(void) {
    /* Opponent (RED) threatens horizontal win at col 3; Bot (YELLOW) must block */
    ProtocolBoardState b;
    engine_init_board(&b);
    drop(&b, 0, PIECE_RED);
    drop(&b, 1, PIECE_RED);
    drop(&b, 2, PIECE_RED);
    drop(&b, 6, PIECE_YELLOW);

    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        int col = bot_choose_move(&b, PIECE_YELLOW, (BotDifficulty)diff);
        assert(col == 3);
    }

    /* Win takes priority over block */
    drop(&b, 5, PIECE_YELLOW);
    drop(&b, 5, PIECE_YELLOW);
    drop(&b, 5, PIECE_YELLOW);
    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        int col = bot_choose_move(&b, PIECE_YELLOW, (BotDifficulty)diff);
        assert(col == 5);
    }
}

static void test_hard_blocks_open_two_trap(void) {
    /* RED has two in a row at (0,2) and (0,3) with both sides (0,1) and (0,4) open.
     * If YELLOW doesn't block col 1 or col 4, RED creates an unstoppable double threat. */
    ProtocolBoardState b;
    engine_init_board(&b);
    drop(&b, 2, PIECE_RED);
    drop(&b, 0, PIECE_YELLOW);
    drop(&b, 3, PIECE_RED);

    int col = bot_choose_move(&b, PIECE_YELLOW, BOT_DIFFICULTY_HARD);
    assert(col == 1 || col == 4);
}

static void test_hard_time_benchmark(void) {
    /* Empty board and mid-game board must both stay <= 200ms per move */
    ProtocolBoardState boards[3];
    engine_init_board(&boards[0]);

    engine_init_board(&boards[1]);
    drop(&boards[1], 3, PIECE_RED);
    drop(&boards[1], 3, PIECE_YELLOW);
    drop(&boards[1], 2, PIECE_RED);
    drop(&boards[1], 4, PIECE_YELLOW);
    drop(&boards[1], 4, PIECE_RED);
    drop(&boards[1], 2, PIECE_YELLOW);

    engine_init_board(&boards[2]);
    drop(&boards[2], 3, PIECE_RED);
    drop(&boards[2], 2, PIECE_YELLOW);
    drop(&boards[2], 4, PIECE_RED);
    drop(&boards[2], 3, PIECE_YELLOW);
    drop(&boards[2], 2, PIECE_RED);
    drop(&boards[2], 4, PIECE_YELLOW);
    drop(&boards[2], 1, PIECE_RED);
    drop(&boards[2], 5, PIECE_YELLOW);

    int64_t worst_ms = 0;
    for (int i = 0; i < 3; ++i) {
        int64_t t0 = now_ms();
        int col = bot_choose_move(&boards[i], PIECE_RED, BOT_DIFFICULTY_HARD);
        int64_t elapsed = now_ms() - t0;
        assert(engine_can_drop(&boards[i], col));
        assert(elapsed <= 200);
        if (elapsed > worst_ms) worst_ms = elapsed;
    }

    printf("AI Bot: immediate win/block (EASY/MEDIUM/HARD), trap defense, HARD max=%lldms (<=200ms) PASS\n",
           (long long)worst_ms);
}

int main(void) {
    test_invalid_and_full_board();
    test_immediate_win_all_levels();
    test_immediate_block_all_levels();
    test_hard_blocks_open_two_trap();
    test_hard_time_benchmark();
    return 0;
}
