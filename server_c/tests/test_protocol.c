/**
 * @file test_protocol.c
 * @brief Unit tests for protocol.h (v2.1) helpers, state matrix, and edge-case validators.
 */

#include "../protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void test_validators(void) {
    assert(protocol_is_valid_username("hieu"));
    assert(protocol_is_valid_username("A_b_09"));
    assert(protocol_is_valid_username("1234567890123456"));
    assert(!protocol_is_valid_username("ab"));
    assert(!protocol_is_valid_username("12345678901234567"));
    assert(!protocol_is_valid_username("bad user"));
    assert(!protocol_is_valid_username("bad-user"));

    assert(protocol_is_valid_password("123456"));
    assert(!protocol_is_valid_password("12345"));
    assert(!protocol_is_valid_password("123 456"));

    assert(protocol_is_valid_turn_time(0));
    assert(protocol_is_valid_turn_time(5));
    assert(protocol_is_valid_turn_time(30));
    assert(protocol_is_valid_turn_time(120));
    assert(!protocol_is_valid_turn_time(-1));
    assert(!protocol_is_valid_turn_time(4));
    assert(!protocol_is_valid_turn_time(121));

    assert(protocol_has_bot_prefix("BOT_EASY"));
    assert(protocol_has_bot_prefix("bot_custom"));
    assert(protocol_has_bot_prefix("BoT_1"));
    assert(!protocol_has_bot_prefix("robot_1"));

    assert(protocol_opposite_color(PIECE_RED) == PIECE_YELLOW);
    assert(protocol_opposite_color(PIECE_YELLOW) == PIECE_RED);
    assert(protocol_opposite_color(PIECE_NONE) == PIECE_NONE);
}

static void test_command_and_state_matrix(void) {
    assert(strcmp(PROTOCOL_VERSION, "2.1") == 0);

    assert(protocol_is_known_command(CMD_PING));
    assert(protocol_is_known_command(CMD_REGISTER));
    assert(protocol_is_known_command(CMD_MOVE));
    assert(protocol_is_known_command(CMD_FIND_MATCH));
    assert(!protocol_is_known_command("FOO_BAR"));
    assert(!protocol_is_known_command(""));
    assert(!protocol_is_known_command(NULL));

    assert(protocol_is_cmd_allowed_in_state(CMD_PING, CLIENT_STATE_CONNECTED));
    assert(protocol_is_cmd_allowed_in_state(CMD_REGISTER, CLIENT_STATE_CONNECTED));
    assert(protocol_is_cmd_allowed_in_state(CMD_LOGIN, CLIENT_STATE_CONNECTED));
    assert(!protocol_is_cmd_allowed_in_state(CMD_MOVE, CLIENT_STATE_CONNECTED));
    assert(!protocol_is_cmd_allowed_in_state(CMD_LOGIN, CLIENT_STATE_IDLE));

    assert(protocol_is_cmd_allowed_in_state(CMD_CHALLENGE, CLIENT_STATE_IDLE));
    assert(protocol_is_cmd_allowed_in_state(CMD_REMATCH, CLIENT_STATE_IDLE));
    assert(!protocol_is_cmd_allowed_in_state(CMD_LEAVE_ROOM, CLIENT_STATE_IDLE));
    assert(protocol_is_cmd_allowed_in_state(CMD_LEAVE_ROOM, CLIENT_STATE_IN_ROOM));
    assert(protocol_is_cmd_allowed_in_state(CMD_LIST_PLAYERS, CLIENT_STATE_IN_ROOM));
    assert(!protocol_is_cmd_allowed_in_state(CMD_CHALLENGE, CLIENT_STATE_IN_ROOM));

    assert(protocol_is_cmd_allowed_in_state(CMD_MOVE, CLIENT_STATE_IN_GAME));
    assert(protocol_is_cmd_allowed_in_state(CMD_PAUSE_OFFER, CLIENT_STATE_IN_GAME));
    assert(protocol_is_cmd_allowed_in_state(CMD_RESUME, CLIENT_STATE_IN_GAME));
    assert(!protocol_is_cmd_allowed_in_state(CMD_CREATE_ROOM, CLIENT_STATE_IN_GAME));

    assert(protocol_is_cmd_blocked_while_searching(CMD_CANCEL_MATCH, false));
    assert(!protocol_is_cmd_blocked_while_searching(CMD_CHALLENGE, false));
    assert(!protocol_is_cmd_blocked_while_searching(CMD_CANCEL_MATCH, true));
    assert(protocol_is_cmd_blocked_while_searching(CMD_CHALLENGE, true));
    assert(protocol_is_cmd_blocked_while_searching(CMD_PLAY_BOT, true));
    assert(protocol_is_cmd_blocked_while_searching(CMD_CREATE_ROOM, true));
}

static void test_controls_and_rematch_struct(void) {
    ProtocolMatchControls ctrl;
    memset(&ctrl, 0, sizeof(ctrl));
    ctrl.turn_time_sec = 30;
    ctrl.turn_start_time = 100;
    ctrl.draw_offered_by = PIECE_RED;
    ctrl.pause_offered_by = PIECE_YELLOW;

    protocol_controls_on_valid_move(&ctrl, 110);
    assert(ctrl.turn_start_time == 110);
    assert(ctrl.draw_offered_by == PIECE_NONE);
    assert(ctrl.pause_offered_by == PIECE_NONE);

    protocol_controls_on_pause(&ctrl, PIECE_RED, 120);
    assert(ctrl.is_paused);
    assert(ctrl.pause_start_time == 120);

    protocol_controls_on_resume(&ctrl, 135);
    assert(!ctrl.is_paused);
    assert(ctrl.turn_start_time == 125); /* 110 + (135 - 120) */

    ProtocolRematchState rm;
    memset(&rm, 0, sizeof(rm));
    snprintf(rm.last_opponent, sizeof(rm.last_opponent), "hao");
    rm.last_color = PIECE_RED;
    rm.last_turn_time_sec = 45;
    rm.rematch_available = true;
    assert(protocol_opposite_color(rm.last_color) == PIECE_YELLOW);
    assert(rm.last_turn_time_sec == 45);
}

int main(void) {
    test_validators();
    test_command_and_state_matrix();
    test_controls_and_rematch_struct();
    printf("PASS: test_protocol (Protocol v%s)\n", PROTOCOL_VERSION);
    return 0;
}
