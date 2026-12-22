/**
 * @file ai_bot.c
 * @brief Connect Four AI Bot (EASY / MEDIUM / HARD) with Alpha-Beta Pruning
 *        and CLOCK_MONOTONIC Iterative Deepening (Owner: B / A+B, Issue #11).
 */
#include "ai_bot.h"
#include "game_engine.h"

#include <stdint.h>
#include <time.h>

static const int COL_ORDER[BOARD_COLS] = {3, 2, 4, 1, 5, 0, 6};
static const int EASY_WEIGHTS[BOARD_COLS] = {1, 2, 4, 6, 4, 2, 1};

#define AI_INF_SCORE         10000000
#define AI_WIN_SCORE         1000000
#define AI_MEDIUM_DEPTH      4
#define AI_HARD_MAX_DEPTH    10
#define AI_HARD_BUDGET_NS    (140LL * 1000000LL) /* 140 ms cap (< 150-200 ms limit) */

typedef struct {
    PieceColor bot_color;
    PieceColor opp_color;
    bool use_deadline;
    int64_t deadline_ns;
    bool timed_out;
    uint32_t nodes;
} SearchContext;

static int64_t monotonic_now_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static uint64_t next_rng(void) {
    static uint64_t state = 0;
    if (state == 0) {
        int64_t t = monotonic_now_ns();
        state = (uint64_t)t ^ 0x9E3779B97F4A7C15ULL;
        if (state == 0) state = 0xD1B54A32D192ED03ULL;
    }
    state ^= state >> 12;
    state ^= state << 25;
    state ^= state >> 27;
    return state * 0x2545F4914F6CDD1DULL;
}

static int drop_col(ProtocolBoardState *b, int col, PieceColor color) {
    if (col < 0 || col >= BOARD_COLS || b->grid[BOARD_ROWS - 1][col] != PIECE_NONE) return -1;
    for (int r = 0; r < BOARD_ROWS; ++r) {
        if (b->grid[r][col] == PIECE_NONE) {
            b->grid[r][col] = color;
            return r;
        }
    }
    return -1;
}

static void undo_col(ProtocolBoardState *b, int row, int col) {
    b->grid[row][col] = PIECE_NONE;
}

static int count_empty_cells(const ProtocolBoardState *b) {
    int empty = 0;
    for (int r = 0; r < BOARD_ROWS; ++r) {
        for (int c = 0; c < BOARD_COLS; ++c) {
            if (b->grid[r][c] == PIECE_NONE) ++empty;
        }
    }
    return empty;
}

static int find_immediate_win(ProtocolBoardState *b, PieceColor color) {
    for (int i = 0; i < BOARD_COLS; ++i) {
        int col = COL_ORDER[i];
        int row = drop_col(b, col, color);
        if (row < 0) continue;
        bool won = engine_check_win(b, row, col, color);
        undo_col(b, row, col);
        if (won) return col;
    }
    return -1;
}

static int score_window(int bot_cnt, int opp_cnt) {
    if (bot_cnt > 0 && opp_cnt > 0) return 0;
    if (bot_cnt == 4) return 100000;
    if (opp_cnt == 4) return -100000;
    if (bot_cnt == 3) return 16;
    if (bot_cnt == 2) return 4;
    if (opp_cnt == 3) return -20;
    if (opp_cnt == 2) return -4;
    return 0;
}

static int evaluate_board(const ProtocolBoardState *b, PieceColor bot_color, PieceColor opp_color) {
    int score = 0;

    /* Center control bonus */
    for (int r = 0; r < BOARD_ROWS; ++r) {
        if (b->grid[r][3] == bot_color) score += 4;
        else if (b->grid[r][3] == opp_color) score -= 4;
        if (b->grid[r][2] == bot_color) score += 2;
        else if (b->grid[r][2] == opp_color) score -= 2;
        if (b->grid[r][4] == bot_color) score += 2;
        else if (b->grid[r][4] == opp_color) score -= 2;
    }

    /* Horizontal windows */
    for (int r = 0; r < BOARD_ROWS; ++r) {
        for (int c = 0; c <= BOARD_COLS - 4; ++c) {
            int bot_cnt = 0, opp_cnt = 0;
            for (int k = 0; k < 4; ++k) {
                PieceColor cell = b->grid[r][c + k];
                if (cell == bot_color) ++bot_cnt;
                else if (cell == opp_color) ++opp_cnt;
            }
            score += score_window(bot_cnt, opp_cnt);
        }
    }

    /* Vertical windows */
    for (int c = 0; c < BOARD_COLS; ++c) {
        for (int r = 0; r <= BOARD_ROWS - 4; ++r) {
            int bot_cnt = 0, opp_cnt = 0;
            for (int k = 0; k < 4; ++k) {
                PieceColor cell = b->grid[r + k][c];
                if (cell == bot_color) ++bot_cnt;
                else if (cell == opp_color) ++opp_cnt;
            }
            score += score_window(bot_cnt, opp_cnt);
        }
    }

    /* Positive-slope diagonals */
    for (int r = 0; r <= BOARD_ROWS - 4; ++r) {
        for (int c = 0; c <= BOARD_COLS - 4; ++c) {
            int bot_cnt = 0, opp_cnt = 0;
            for (int k = 0; k < 4; ++k) {
                PieceColor cell = b->grid[r + k][c + k];
                if (cell == bot_color) ++bot_cnt;
                else if (cell == opp_color) ++opp_cnt;
            }
            score += score_window(bot_cnt, opp_cnt);
        }
    }

    /* Negative-slope diagonals */
    for (int r = 3; r < BOARD_ROWS; ++r) {
        for (int c = 0; c <= BOARD_COLS - 4; ++c) {
            int bot_cnt = 0, opp_cnt = 0;
            for (int k = 0; k < 4; ++k) {
                PieceColor cell = b->grid[r - k][c + k];
                if (cell == bot_color) ++bot_cnt;
                else if (cell == opp_color) ++opp_cnt;
            }
            score += score_window(bot_cnt, opp_cnt);
        }
    }

    return score;
}

static int alphabeta(ProtocolBoardState *b, int depth, int alpha, int beta,
                     bool maximizing, SearchContext *ctx) {
    if (ctx->use_deadline && ((++ctx->nodes & 1023U) == 0)) {
        if (monotonic_now_ns() >= ctx->deadline_ns) {
            ctx->timed_out = true;
            return 0;
        }
    }

    if (depth == 0) {
        return evaluate_board(b, ctx->bot_color, ctx->opp_color);
    }

    PieceColor mover = maximizing ? ctx->bot_color : ctx->opp_color;
    bool has_move = false;

    if (maximizing) {
        int best = -AI_INF_SCORE;
        for (int i = 0; i < BOARD_COLS; ++i) {
            int col = COL_ORDER[i];
            int row = drop_col(b, col, mover);
            if (row < 0) continue;
            has_move = true;

            int val;
            if (engine_check_win(b, row, col, mover)) {
                val = AI_WIN_SCORE + depth;
            } else {
                val = alphabeta(b, depth - 1, alpha, beta, false, ctx);
            }
            undo_col(b, row, col);

            if (ctx->timed_out) return 0;
            if (val > best) best = val;
            if (best > alpha) alpha = best;
            if (alpha >= beta) break;
        }
        return has_move ? best : 0;
    } else {
        int best = AI_INF_SCORE;
        for (int i = 0; i < BOARD_COLS; ++i) {
            int col = COL_ORDER[i];
            int row = drop_col(b, col, mover);
            if (row < 0) continue;
            has_move = true;

            int val;
            if (engine_check_win(b, row, col, mover)) {
                val = -(AI_WIN_SCORE + depth);
            } else {
                val = alphabeta(b, depth - 1, alpha, beta, true, ctx);
            }
            undo_col(b, row, col);

            if (ctx->timed_out) return 0;
            if (val < best) best = val;
            if (best < beta) beta = best;
            if (alpha >= beta) break;
        }
        return has_move ? best : 0;
    }
}

static int choose_easy_move(const int *valid_cols, int valid_count) {
    int total_weight = 0;
    for (int i = 0; i < valid_count; ++i) {
        total_weight += EASY_WEIGHTS[valid_cols[i]];
    }
    int pick = (int)(next_rng() % (uint64_t)total_weight);
    int acc = 0;
    for (int i = 0; i < valid_count; ++i) {
        acc += EASY_WEIGHTS[valid_cols[i]];
        if (pick < acc) return valid_cols[i];
    }
    return valid_cols[0];
}

static int choose_medium_move(ProtocolBoardState *work, const int *valid_cols, int valid_count,
                              PieceColor bot_color, PieceColor opp_color) {
    SearchContext ctx = {
        .bot_color = bot_color,
        .opp_color = opp_color,
        .use_deadline = false,
        .deadline_ns = 0,
        .timed_out = false,
        .nodes = 0
    };

    int best_col = valid_cols[0];
    int best_score = -AI_INF_SCORE;
    int second_col = -1;
    int second_score = -AI_INF_SCORE;

    for (int i = 0; i < valid_count; ++i) {
        int col = valid_cols[i];
        int row = drop_col(work, col, bot_color);
        if (row < 0) continue;

        int score;
        if (engine_check_win(work, row, col, bot_color)) {
            score = AI_WIN_SCORE + AI_MEDIUM_DEPTH;
        } else {
            score = alphabeta(work, AI_MEDIUM_DEPTH - 1, -AI_INF_SCORE, AI_INF_SCORE, false, &ctx);
        }
        undo_col(work, row, col);

        if (score > best_score) {
            second_col = best_col;
            second_score = best_score;
            best_col = col;
            best_score = score;
        } else if (score > second_score) {
            second_col = col;
            second_score = score;
        }
    }

    /* ~15% chance to pick a close 2nd-best move when the position is not critical */
    if (second_col >= 0 &&
        best_score < AI_WIN_SCORE / 2 &&
        second_score > -(AI_WIN_SCORE / 2) &&
        (best_score - second_score) <= 25 &&
        (next_rng() % 100U) < 15U) {
        return second_col;
    }
    return best_col;
}

static int choose_hard_move(ProtocolBoardState *work, const int *valid_cols, int valid_count,
                            PieceColor bot_color, PieceColor opp_color) {
    int64_t start_ns = monotonic_now_ns();
    SearchContext ctx = {
        .bot_color = bot_color,
        .opp_color = opp_color,
        .use_deadline = true,
        .deadline_ns = start_ns + AI_HARD_BUDGET_NS,
        .timed_out = false,
        .nodes = 0
    };

    int empty_cells = count_empty_cells(work);
    int max_depth = empty_cells < AI_HARD_MAX_DEPTH ? empty_cells : AI_HARD_MAX_DEPTH;
    int overall_best_col = valid_cols[0];

    for (int depth = 1; depth <= max_depth; ++depth) {
        int order[BOARD_COLS];
        int n = 0;
        order[n++] = overall_best_col;
        for (int i = 0; i < valid_count; ++i) {
            if (valid_cols[i] != overall_best_col) {
                order[n++] = valid_cols[i];
            }
        }

        int iter_best_col = order[0];
        int iter_best_score = -AI_INF_SCORE;
        int alpha = -AI_INF_SCORE;
        int beta = AI_INF_SCORE;

        for (int i = 0; i < n; ++i) {
            int col = order[i];
            int row = drop_col(work, col, bot_color);
            if (row < 0) continue;

            int score;
            if (engine_check_win(work, row, col, bot_color)) {
                score = AI_WIN_SCORE + depth;
            } else {
                score = alphabeta(work, depth - 1, alpha, beta, false, &ctx);
            }
            undo_col(work, row, col);

            if (ctx.timed_out) break;
            if (score > iter_best_score) {
                iter_best_score = score;
                iter_best_col = col;
            }
            if (iter_best_score > alpha) alpha = iter_best_score;
        }

        if (ctx.timed_out) break;
        overall_best_col = iter_best_col;

        /* Stop early if a forced win is already proven */
        if (iter_best_score >= AI_WIN_SCORE / 2) break;
        if (monotonic_now_ns() >= ctx.deadline_ns) break;
    }

    return overall_best_col;
}

int bot_choose_move(const ProtocolBoardState *board, PieceColor bot_color, BotDifficulty diff) {
    if (!board || (bot_color != PIECE_RED && bot_color != PIECE_YELLOW)) return -1;

    int valid_cols[BOARD_COLS];
    int valid_count = 0;
    for (int i = 0; i < BOARD_COLS; ++i) {
        if (engine_can_drop(board, COL_ORDER[i])) {
            valid_cols[valid_count++] = COL_ORDER[i];
        }
    }
    if (valid_count == 0) return -1;
    if (valid_count == 1) return valid_cols[0];

    ProtocolBoardState work = *board;
    PieceColor opp_color = protocol_opposite_color(bot_color);

    /* 1. Always take an immediate winning move */
    int win_col = find_immediate_win(&work, bot_color);
    if (win_col >= 0) return win_col;

    /* 2. Always block an immediate opponent winning move */
    int block_col = find_immediate_win(&work, opp_color);
    if (block_col >= 0) return block_col;

    /* 3. Difficulty-specific strategy */
    switch (diff) {
        case BOT_DIFFICULTY_EASY:
            return choose_easy_move(valid_cols, valid_count);
        case BOT_DIFFICULTY_HARD:
            return choose_hard_move(&work, valid_cols, valid_count, bot_color, opp_color);
        case BOT_DIFFICULTY_MEDIUM:
        default:
            return choose_medium_move(&work, valid_cols, valid_count, bot_color, opp_color);
    }
}
