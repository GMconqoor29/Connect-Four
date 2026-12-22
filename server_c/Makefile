# ============================================================================
# Connect Four Online - C Server Makefile (Group 10 - Protocol v2.1)
# ============================================================================

CC       := gcc
CFLAGS   := -Wall -Wextra -std=c11 -D_GNU_SOURCE -O2 -g

# Cross-distro include & library detection (Ubuntu/Debian & Arch/Fedora)
HAVE_LIBPQ := $(shell if pkg-config --exists libpq 2>/dev/null || [ -f /usr/include/libpq-fe.h ] || [ -f /usr/include/postgresql/libpq-fe.h ]; then echo 1; else echo 0; fi)

CJSON_CFLAGS := $(shell pkg-config --cflags libcjson 2>/dev/null || echo "-I/usr/include/cjson")
CJSON_LIBS   := $(shell pkg-config --libs libcjson 2>/dev/null || echo "-lcjson")

ifeq ($(HAVE_LIBPQ),1)
PG_CFLAGS := -DHAVE_LIBPQ=1 $(shell pkg-config --cflags libpq 2>/dev/null || echo "-I/usr/include/postgresql")
PG_LIBS   := $(shell pkg-config --libs libpq 2>/dev/null || echo "-lpq")
else
PG_CFLAGS := -DHAVE_LIBPQ=0
PG_LIBS   :=
endif

INCLUDES := -Iinclude $(PG_CFLAGS) $(CJSON_CFLAGS)
LDLIBS   := $(PG_LIBS) $(CJSON_LIBS) -lcrypt -lm

TARGET    := connect4_server
SRC_DIR   := src
INC_DIR   := include
BUILD_DIR := build
TEST_DIR  := tests

# Automatically pick up existing .c source files in server_c/src/
SRCS     := $(wildcard $(SRC_DIR)/*.c)
HEADERS  := $(wildcard $(INC_DIR)/*.h)
OBJS     := $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/%.o,$(SRCS))
LIB_OBJS := $(filter-out $(BUILD_DIR)/main.o,$(OBJS))

# Unit test binaries built from tests/test_*.c
TEST_SRCS := $(wildcard $(TEST_DIR)/test_*.c)
TEST_BINS := $(patsubst $(TEST_DIR)/%.c,$(BUILD_DIR)/%,$(TEST_SRCS))

.PHONY: all clean check-protocol test test-database

all: $(TARGET)

$(TARGET): $(OBJS)
	@if [ -z "$(OBJS)" ]; then \
		echo "No .c files found yet. Checking protocol.h syntax..."; \
		$(CC) $(CFLAGS) $(INCLUDES) -fsyntax-only $(INC_DIR)/protocol.h && echo "protocol.h syntax OK."; \
	else \
		$(CC) $(CFLAGS) -o $@ $(OBJS) $(LDLIBS); \
	fi

$(BUILD_DIR)/%.o: $(SRC_DIR)/%.c $(HEADERS) | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -c $< -o $@

$(BUILD_DIR)/test_%: $(TEST_DIR)/test_%.c $(LIB_OBJS) $(HEADERS) | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB_OBJS) $(LDLIBS)

# Framing/lobby tests deliberately use an isolated in-memory fixture, never production DB.
$(BUILD_DIR)/test_framing_and_lobby: $(TEST_DIR)/test_framing_and_lobby.c $(TEST_DIR)/support/database_stub.c $(TEST_DIR)/support/match_stub.c $(LIB_OBJS) $(HEADERS) | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(TEST_DIR)/test_framing_and_lobby.c $(TEST_DIR)/support/database_stub.c $(TEST_DIR)/support/match_stub.c $(filter-out $(BUILD_DIR)/database.o $(BUILD_DIR)/match.o,$(LIB_OBJS)) $(LDLIBS)

# Deterministic match tests inject clock values, persistence failures and event capture.
$(BUILD_DIR)/test_match: $(TEST_DIR)/test_match.c $(BUILD_DIR)/match.o $(BUILD_DIR)/game_engine.o $(BUILD_DIR)/elo.o $(HEADERS) | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(BUILD_DIR)/match.o $(BUILD_DIR)/game_engine.o $(BUILD_DIR)/elo.o $(LDLIBS)

$(BUILD_DIR)/integration_database: $(TEST_DIR)/integration_database.c $(BUILD_DIR)/database.o $(HEADERS) | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(BUILD_DIR)/database.o $(LDLIBS)

test-database: $(BUILD_DIR)/integration_database $(TARGET)
	./$(BUILD_DIR)/integration_database

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

check-protocol:
	@for h in $(INC_DIR)/protocol.h $(filter-out $(INC_DIR)/protocol.h,$(HEADERS)); do \
		$(CC) $(CFLAGS) $(INCLUDES) -x c-header -fsyntax-only "$$h" || exit 1; \
	done
	@echo "All C header contracts (v2.1) syntax check passed (HAVE_LIBPQ=$(HAVE_LIBPQ))."

test: check-protocol $(TEST_BINS)
	@if [ -z "$(TEST_BINS)" ]; then \
		echo "No unit tests in $(TEST_DIR)/test_*.c yet (protocol check passed)."; \
	else \
		for bin in $(TEST_BINS); do \
			echo "=== Running $$bin ==="; \
			./$$bin || exit 1; \
		done; \
		echo "All unit tests passed."; \
	fi

clean:
	rm -rf $(BUILD_DIR) $(TARGET)
