#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

#include "json/nlohmann/json.hpp"

namespace vwmcp {

inline constexpr const char* kProtocolVersion = "3.0.0";
inline constexpr const char* kPluginVersion   = "3.11.0";
inline constexpr int         kDefaultPort     = 9878;
inline constexpr const char* kEnvPort         = "VW_MCP_PORT";
inline constexpr const char* kEnvRuntimeDir   = "VW_MCP_RUNTIME_DIR";
inline constexpr const char* kFallbackRuntimeDir =
    "~/.vectorworks-mcp/vw_runtime";
inline constexpr int         kDefaultTimeoutMs = 30000;
inline constexpr int         kMinTimeoutMs     = 500;
inline constexpr int         kMaxTimeoutMs     = 300000;
inline constexpr std::size_t kMaxLineBytes     = 32u * 1024u * 1024u; // 32 MiB

inline std::string SafeDump(const nlohmann::json& j) {
    return j.dump(-1, ' ', false, nlohmann::json::error_handler_t::replace);
}

inline int ClampTimeoutMs(int ms) {
    if (ms < kMinTimeoutMs) return kMinTimeoutMs;
    if (ms > kMaxTimeoutMs) return kMaxTimeoutMs;
    return ms;
}

inline nlohmann::json MakeSuccessResponse(
    const std::string& id,
    nlohmann::json result,
    const std::string& stdout_str,
    const std::string& stderr_str,
    double elapsed_ms)
{
    return nlohmann::json{
        {"id", id},
        {"ok", true},
        {"result", std::move(result)},
        {"stdout", stdout_str},
        {"stderr", stderr_str},
        {"elapsed_ms", elapsed_ms},
    };
}

inline nlohmann::json MakeErrorResponse(
    const std::string& id,
    const std::string& code,
    const std::string& message,
    const std::string& traceback = "",
    const std::string& stdout_str = "",
    const std::string& stderr_str = "",
    double elapsed_ms = 0.0)
{
    return nlohmann::json{
        {"id", id},
        {"ok", false},
        {"error", {
            {"code", code},
            {"message", message},
            {"traceback", traceback},
        }},
        {"stdout", stdout_str},
        {"stderr", stderr_str},
        {"elapsed_ms", elapsed_ms},
    };
}

void LogInfo(const std::string& msg);
void LogError(const std::string& msg);

} // namespace vwmcp
