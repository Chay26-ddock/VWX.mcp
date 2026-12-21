SDK_LIB     ?= $(if $(VW_SDK),$(VW_SDK),$(HOME)/Desktop/SDK/SDKVW(832364)/SDKLib)
SDK_ROOT    ?= $(SDK_LIB)
RUNTIME_DIR ?= ~/.vectorworks-mcp/vw_runtime
PLUGIN_NAME := VectorworksMCP

BUILD_DIR   ?= build
OBJ_DIR     := $(BUILD_DIR)/obj
BUNDLE_DIR  := $(BUILD_DIR)/$(PLUGIN_NAME).vwlibrary
BIN_PATH    := $(BUNDLE_DIR)/Contents/MacOS/$(PLUGIN_NAME)
PLIST_DST   := $(BUNDLE_DIR)/Contents/Info.plist
RT_FILE_DST := $(BUNDLE_DIR)/Contents/Resources/runtime_dir.txt

ifeq ($(UNIVERSAL),1)
ARCH_FLAGS := -arch arm64 -arch x86_64
else
ARCH_FLAGS := -arch arm64
endif

CXX := clang++

CXXFLAGS := $(ARCH_FLAGS) \
	-x objective-c++ \
	-std=c++20 \
	-stdlib=libc++ \
	-mmacosx-version-min=14.0 \
	-O2 \
	-fPIC \
	-fvisibility=default \
	-Wall -Wextra -Wno-unused-parameter -Wno-deprecated-declarations \
	-ffile-prefix-map="$(SDK_ROOT)=SDKLib" \
	-ffile-prefix-map="$(HOME)=~" \
	-DRELEASE_BLD \
	-isystem "$(SDK_ROOT)/Include" \
	-isystem "$(SDK_ROOT)/Include/Kernel" \
	-isystem "$(SDK_ROOT)/Include/OnlyMac" \
	-isystem "$(SDK_ROOT)/Include/Interfaces" \
	-isystem "$(SDK_ROOT)/Include/VWMM" \
	-Isrc

LDFLAGS := $(ARCH_FLAGS) \
	-bundle \
	-stdlib=libc++ \
	-mmacosx-version-min=14.0 \
	-L"$(SDK_ROOT)/LibMac/Release" \
	-F"$(SDK_ROOT)/LibMac/Release" \
	-lVWSDK \
	-framework VWMM \
	-framework Cocoa \
	-framework Carbon \
	-framework CoreFoundation

SRCS := \
	src/MainThreadDispatch.mm \
	src/ViewportAutoUpdater.mm \
	src/BridgeServer.mm \
	src/NativeCommands.mm \
	src/ModuleMain.mm

OBJS := $(patsubst src/%.mm,$(OBJ_DIR)/%.o,$(SRCS))

.PHONY: all clean verify

all: $(BUNDLE_DIR)

$(OBJ_DIR)/%.o: src/%.mm src/JsonProtocol.h src/MainThreadDispatch.h src/ViewportAutoUpdater.h src/BridgeServer.h src/NativeCommands.h
	@mkdir -p "$(OBJ_DIR)"
	$(CXX) $(CXXFLAGS) -c "$<" -o "$@"

$(BUNDLE_DIR): $(OBJS) Info.plist
	@mkdir -p "$(BUNDLE_DIR)/Contents/MacOS" "$(BUNDLE_DIR)/Contents/Resources"
	$(CXX) $(OBJS) $(LDFLAGS) -o "$(BIN_PATH)"
	cp Info.plist "$(PLIST_DST)"
	printf '%s\n' "$(RUNTIME_DIR)" > "$(RT_FILE_DST)"
	codesign --force --deep --sign - "$(BUNDLE_DIR)"

verify: $(BUNDLE_DIR)
	@echo "=== file ==="
	file "$(BIN_PATH)"
	@echo "=== exported plugin_module symbols ==="
	nm -gU "$(BIN_PATH)" | grep -E "plugin_module_ver|plugin_module_main"
	@echo "=== otool -L ==="
	otool -L "$(BIN_PATH)"
	@echo "=== codesign ==="
	codesign -vv --deep --strict "$(BUNDLE_DIR)"
	@echo "=== runtime_dir.txt ==="
	cat "$(RT_FILE_DST)"
	@test "$$(cat "$(RT_FILE_DST)")" = "~/.vectorworks-mcp/vw_runtime" || { echo "ERROR: runtime_dir.txt mismatch"; exit 1; }
	@echo "=== portability check (zero personal home paths in binary) ==="
	@if strings "$(BIN_PATH)" | grep -E "$(HOME)|/Users/[^/]+/" >/dev/null; then \
		echo "ERROR: hardcoded user path found in binary:"; \
		strings "$(BIN_PATH)" | grep -E "$(HOME)|/Users/[^/]+/" | head -n 20; \
		exit 1; \
	else \
		echo "OK: 0 hardcoded user paths in $(BIN_PATH)"; \
	fi

clean:
	rm -rf "$(BUILD_DIR)"
