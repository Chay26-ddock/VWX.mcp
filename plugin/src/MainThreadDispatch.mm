#ifndef RELEASE_BLD
#define RELEASE_BLD
#endif
#include "VectorworksSDK.h"

#import <Cocoa/Cocoa.h>
#import <CoreFoundation/CoreFoundation.h>

#include "MainThreadDispatch.h"

#include <atomic>
#include <chrono>
#include <exception>
#include <future>
#include <memory>

namespace vwmcp {

namespace {

std::atomic<bool> gMainThreadInFlight{false};

struct InFlightGuard {
    bool acquired{false};
    InFlightGuard() {
        bool expected = false;
        acquired = gMainThreadInFlight.compare_exchange_strong(
            expected, true, std::memory_order_acq_rel);
    }
    ~InFlightGuard() {
        if (acquired) {
            gMainThreadInFlight.store(false, std::memory_order_release);
        }
    }
};

struct PendingTask {
    std::atomic<bool> cancelled{false};
    std::atomic<bool> settled{false};
    std::promise<CommandResult> promise;
    std::function<CommandResult()> work;
    bool require_idle{true};

    void SetResult(CommandResult res) {
        if (!settled.exchange(true, std::memory_order_acq_rel)) {
            promise.set_value(std::move(res));
        }
    }
};

} // namespace

CommandResult DispatchToMainThread(
    std::function<CommandResult()> work,
    int timeout_ms,
    const std::atomic<bool>& shutting_down,
    bool require_idle)
{
    if (shutting_down.load(std::memory_order_acquire)) {
        return CommandResult::Error("internal", "Vectorworks MCP bridge is shutting down");
    }

    const int clamped_ms = ClampTimeoutMs(timeout_ms);
    auto task = std::make_shared<PendingTask>();
    task->work = std::move(work);
    task->require_idle = require_idle;

    std::future<CommandResult> fut = task->promise.get_future();

    CFRunLoopRef mainLoop = CFRunLoopGetMain();
    if (!mainLoop) {
        return CommandResult::Error("internal", "Main CFRunLoop is unavailable");
    }

    CFRunLoopPerformBlock(mainLoop, kCFRunLoopDefaultMode, ^{
        @autoreleasepool {
            if (task->cancelled.load(std::memory_order_acquire)) {
                return;
            }

            if (task->require_idle) {
                if (NSApp != nil && [NSApp modalWindow] != nil) {
                    task->SetResult(CommandResult::Error(
                        "busy",
                        "Vectorworks is displaying a modal dialog; retry after closing it"));
                    return;
                }
                if (gSDK != nullptr && gSDK->IsCurrentlyBuildingAnUndoEvent()) {
                    task->SetResult(CommandResult::Error(
                        "busy",
                        "Vectorworks is in the middle of an active undo transaction; retry shortly"));
                    return;
                }
            }

            InFlightGuard reentrancy_guard;
            if (!reentrancy_guard.acquired) {
                task->SetResult(CommandResult::Error(
                    "busy",
                    "Another Vectorworks MCP command is currently executing on the main thread"));
                return;
            }

            if (task->cancelled.load(std::memory_order_acquire)) {
                return;
            }

            try {
                CommandResult res = task->work();
                task->SetResult(std::move(res));
            } catch (const std::exception& ex) {
                task->SetResult(CommandResult::Error(
                    "internal",
                    std::string("Unhandled C++ exception on main thread: ") + ex.what()));
            } catch (...) {
                task->SetResult(CommandResult::Error(
                    "internal",
                    "Unhandled unknown exception on main thread"));
            }
        }
    });
    CFRunLoopWakeUp(mainLoop);

    const auto deadline =
        std::chrono::steady_clock::now() + std::chrono::milliseconds(clamped_ms);

    while (true) {
        if (shutting_down.load(std::memory_order_acquire)) {
            task->cancelled.store(true, std::memory_order_release);
            return CommandResult::Error("internal", "Vectorworks MCP bridge is shutting down");
        }

        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline) {
            task->cancelled.store(true, std::memory_order_release);
            return CommandResult::Error(
                "timeout",
                "Timed out waiting for Vectorworks main thread (" +
                    std::to_string(clamped_ms) + " ms). Vectorworks may be showing a modal dialog or busy.");
        }

        const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now);
        const auto wait_slice = std::min(remaining, std::chrono::milliseconds(50));
        if (fut.wait_for(wait_slice) == std::future_status::ready) {
            return fut.get();
        }
    }
}

bool TryDispatchIdleTimerTick(
    std::function<void()> work,
    int timeout_ms,
    const std::atomic<bool>& shutting_down,
    std::string& out_skipped_reason)
{
    out_skipped_reason.clear();
    if (shutting_down.load(std::memory_order_acquire)) {
        return false;
    }

    // Fast pre-check so we don't even post a runloop block while an MCP command is active.
    if (gMainThreadInFlight.load(std::memory_order_acquire)) {
        out_skipped_reason = "busy";
        return false;
    }

    CFRunLoopRef mainLoop = CFRunLoopGetMain();
    if (!mainLoop) {
        out_skipped_reason = "busy";
        return false;
    }

    struct IdleOutcome {
        bool ran{false};
        std::string skipped_reason;
    };
    struct PendingIdleTask {
        std::atomic<bool> cancelled{false};
        std::atomic<bool> settled{false};
        std::promise<IdleOutcome> promise;
        std::function<void()> work;

        void Set(IdleOutcome o) {
            if (!settled.exchange(true, std::memory_order_acq_rel)) {
                promise.set_value(std::move(o));
            }
        }
    };

    auto task = std::make_shared<PendingIdleTask>();
    task->work = std::move(work);
    std::future<IdleOutcome> fut = task->promise.get_future();

    CFRunLoopPerformBlock(mainLoop, kCFRunLoopDefaultMode, ^{
        @autoreleasepool {
            if (task->cancelled.load(std::memory_order_acquire)) {
                return;
            }
            if (NSApp != nil && [NSApp modalWindow] != nil) {
                task->Set({false, "modal_window"});
                return;
            }
            if ([NSEvent pressedMouseButtons] != 0) {
                task->Set({false, "mouse_pressed"});
                return;
            }
            if (gSDK == nullptr || gSDK->GetDrawingHeader() == nullptr) {
                task->Set({false, "no_document"});
                return;
            }
            {
                VectorWorks::IApplicationPtr app(VectorWorks::IID_Application);
                if (app != nullptr && app->GetDocumentsCount() == 0) {
                    task->Set({false, "no_document"});
                    return;
                }
            }
            if (gSDK->IsCurrentlyBuildingAnUndoEvent()) {
                task->Set({false, "undo_active"});
                return;
            }

            InFlightGuard reentrancy_guard;
            if (!reentrancy_guard.acquired) {
                task->Set({false, "busy"});
                return;
            }
            if (task->cancelled.load(std::memory_order_acquire)) {
                return;
            }

            try {
                task->work();
                task->Set({true, ""});
            } catch (const std::exception& ex) {
                LogError(std::string("Unhandled exception in idle timer tick: ") + ex.what());
                task->Set({false, "busy"});
            } catch (...) {
                LogError("Unhandled unknown exception in idle timer tick");
                task->Set({false, "busy"});
            }
        }
    });
    CFRunLoopWakeUp(mainLoop);

    const int clamped_ms = ClampTimeoutMs(timeout_ms);
    const auto deadline =
        std::chrono::steady_clock::now() + std::chrono::milliseconds(clamped_ms);

    while (true) {
        if (shutting_down.load(std::memory_order_acquire)) {
            task->cancelled.store(true, std::memory_order_release);
            return false;
        }
        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline) {
            task->cancelled.store(true, std::memory_order_release);
            out_skipped_reason = "busy";
            return false;
        }
        const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now);
        const auto wait_slice = std::min(remaining, std::chrono::milliseconds(50));
        if (fut.wait_for(wait_slice) == std::future_status::ready) {
            IdleOutcome o = fut.get();
            out_skipped_reason = std::move(o.skipped_reason);
            return o.ran;
        }
    }
}

} // namespace vwmcp
