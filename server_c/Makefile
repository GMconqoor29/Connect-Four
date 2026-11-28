# ============================================================================
# Connect Four Online - C Server Makefile (Group 11 - Protocol v2.1)
# ============================================================================

CC       := gcc
CFLAGS   := -Wall -Wextra -std=c11 -D_GNU_SOURCE -O2 -g

# Cross-distro include & library detection (Ubuntu/Debian & Arch/Fedora)
PG_CFLAGS    := $(shell pkg-config --cflags libpq 2>/dev/null || echo "-I/usr/include/postgresql")
CJSON_CFLAGS := $(shell pkg-config --cflags libcjson 2>/dev/null || echo "-I/usr/include/cjson")
PG_LIBS      := $(shell pkg-config --libs libpq 2>/dev/null || echo "-lpq")
CJSON_LIBS   := $(shell pkg-config --libs libcjson 2>/dev/null || echo "-lcjson")

INCLUDES := -I. $(PG_CFLAGS) $(CJSON_CFLAGS)
LDLIBS   := $(PG_LIBS) $(CJSON_LIBS) -lcrypt -lm

TARGET    := connect4_server
BUILD_DIR := build
TEST_DIR  := tests

# Automatically pick up existing .c source files in server_c/
SRCS     := $(wildcard *.c)
OBJS     := $(patsubst %.c,$(BUILD_DIR)/%.o,$(SRCS))
LIB_OBJS := $(filter-out $(BUILD_DIR)/main.o,$(OBJS))

# Unit test binaries built from tests/test_*.c
TEST_SRCS := $(wildcard $(TEST_DIR)/test_*.c)
TEST_BINS := $(patsubst $(TEST_DIR)/%.c,$(BUILD_DIR)/%,$(TEST_SRCS))

.PHONY: all clean check-protocol test

all: $(TARGET)

$(TARGET): $(OBJS)
	@if [ -z "$(OBJS)" ]; then \
		echo "No .c files found yet. Checking protocol.h syntax..."; \
		$(CC) $(CFLAGS) -fsyntax-only protocol.h && echo "protocol.h syntax OK."; \
	else \
		$(CC) $(CFLAGS) -o $@ $(OBJS) $(LDLIBS); \
	fi

$(BUILD_DIR)/%.o: %.c protocol.h | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -c $< -o $@

$(BUILD_DIR)/test_%: $(TEST_DIR)/test_%.c $(LIB_OBJS) protocol.h | $(BUILD_DIR)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< $(LIB_OBJS) $(LDLIBS)

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

check-protocol:
	$(CC) $(CFLAGS) -fsyntax-only protocol.h
	@echo "protocol.h (v2.1) syntax check passed."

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
