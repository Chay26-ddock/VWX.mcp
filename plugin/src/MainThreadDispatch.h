#pragma once

#include <atomic>
#include <functional>
#include <string>

#include "JsonProtocol.h"

namespace vwmcp {

struct CommandResult {
    bool ok{true};
    nlohmann::json result = nlohmann::json::object();
    std::string error_code;
    std::string error_message;
    std::string error_traceback;
    std::string stdout_str;
    std::string stderr_str;

    static CommandResult Success(
        nlohmann::json res,
        std::string out = {},
        std::string err = {})
    {
        CommandResult r;
        r.ok = true;
        r.result = std::move(res);
        r.stdout_str = std::move(out);
        r.stderr_str = std::move(err);
        return r;
    }

    static CommandResult Error(
        std::string code,
        std::string msg,
        std::string tb = {},
        std::string out = {},
        std::string err = {})
    {
        CommandResult r;
        r.ok = false;
        r.error_code = std::move(code);
        r.error_message = std::move(msg);
        r.error_traceback = std::move(tb);
        r.stdout_str = std::move(out);
        r.stderr_str = std::move(err);
        return r;
    }
};

// Executes `work` on Vectorworks's main thread when the main CFRunLoop is in
// kCFRunLoopDefaultMode (i.e. idle at top level, NOT inside modal dialogs or
// tracking loops). Also checks [NSApp modalWindow] == nil and
// !gSDK->IsCurrentlyBuildingAnUndoEvent().
//
// Safe against timeouts and shutdown: if timeout expires or shutting_down turns
// true before main-thread execution starts, the pending block sees `cancelled`
// and becomes a no-op without touching any stack state.
CommandResult DispatchToMainThread(
    std::function<CommandResult()> work,
    int timeout_ms,
    const std::atomic<bool>& shutting_down,
    bool require_idle = true);

// Non-intrusive idle-timer dispatch for background maintenance (e.g. viewport
// auto-update). Returns true if `work` ran on the main thread; returns false
// and populates `out_skipped_reason` ("busy"|"modal_window"|"mouse_pressed"|
// "undo_active"|"no_document"|"") if skipped or shutting down.
bool TryDispatchIdleTimerTick(
    std::function<void()> work,
    int timeout_ms,
    const std::atomic<bool>& shutting_down,
    std::string& out_skipped_reason);

} // namespace vwmcp
