#pragma once

#include <string>

#include "MainThreadDispatch.h"

namespace vwmcp {

// Resolves vw_runtime directory in priority order:
//   1. params["runtime_dir"] (if non-empty string)
//   2. getenv("VW_MCP_RUNTIME_DIR")
//   3. <bundle>/Contents/Resources/runtime_dir.txt
//   4. kFallbackRuntimeDir
std::string ResolveRuntimeDir(
    const nlohmann::json& params,
    const std::string& bundle_runtime_dir);

// Reads <bundle_resources_dir>/runtime_dir.txt if present, else returns empty string.
std::string ReadBundleRuntimeDir(const std::string& bundle_resources_dir);

// True when Vectorworks has a drawing open (a blank Untitled drawing counts).
// MUST be called on Vectorworks's main thread!
bool HasOpenDocument();

// Executes any of the 11 main-thread native methods (`host_info`, `capture_viewport`,
// `set_view`, `set_render_mode`, `list_saved_views`, `restore_saved_view`,
// `do_menu`, `set_tool`, `execute_python`, `execute_vectorscript`, `run_command`).
// MUST be called on Vectorworks's main thread!
CommandResult ExecuteNativeCommandOnMainThread(
    const std::string& method,
    const nlohmann::json& params,
    const std::string& bundle_runtime_dir);

} // namespace vwmcp
