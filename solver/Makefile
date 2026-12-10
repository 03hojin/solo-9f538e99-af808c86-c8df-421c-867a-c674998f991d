# Build the C++ oxygen solver shared/static libraries and CLI bench tool.
CXX      ?= g++
CXXFLAGS ?= -O3 -std=c++17 -Wall -Wextra -fPIC
AR       ?= ar

BUILD := build

LIB_SRC := oxygen_solver.cpp
LIB_OBJ := $(BUILD)/oxygen_solver.o

.PHONY: all clean

all: $(BUILD)/liboxsolver.so $(BUILD)/liboxsolver.a $(BUILD)/oxs_cli

$(BUILD):
	mkdir -p $(BUILD)

$(LIB_OBJ): $(LIB_SRC) oxygen_solver.h | $(BUILD)
	$(CXX) $(CXXFLAGS) -c $(LIB_SRC) -o $@

$(BUILD)/liboxsolver.so: $(LIB_OBJ)
	$(CXX) -shared -o $@ $^

$(BUILD)/liboxsolver.a: $(LIB_OBJ)
	$(AR) rcs $@ $^

$(BUILD)/oxs_cli: cli.cpp $(BUILD)/liboxsolver.a oxygen_solver.h | $(BUILD)
	$(CXX) $(CXXFLAGS) cli.cpp $(BUILD)/liboxsolver.a -o $@

clean:
	rm -rf $(BUILD)
