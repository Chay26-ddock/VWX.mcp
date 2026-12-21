#ifndef RELEASE_BLD
#define RELEASE_BLD
#endif
#include "VectorworksSDK.h"

#import <Cocoa/Cocoa.h>

#include "ViewportAutoUpdater.h"
#include "NativeCommands.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <unordered_set>

namespace vwmcp {

namespace {

constexpr double kMinIntervalSec = 5.0;
constexpr double kMaxIntervalSec = 3600.0;
constexpr int    kMinMaxPerTick  = 1;
constexpr int    kMaxMaxPerTick  = 200;

double NowEpochSec() {
    using namespace std::chrono;
    return duration<double>(system_clock::now().time_since_epoch()).count();
}

bool IsSheetLayer(MCObjectHandle hLayer) {
    if (!hLayer || gSDK == nullptr) return false;
    Sint16 layer_type = 0;
    TVariableBlock block(layer_type);
    if (!gSDK->GetObjectVariable(hLayer, ovLayerType, block)) return false;
    block.GetSint16(layer_type);
    return layer_type == kLayerSheet;
}

bool IsViewportDirty(MCObjectHandle hVP) {
    if (!hVP || gSDK == nullptr) return false;
    Boolean is_dirty = false;
    TVariableBlock block(is_dirty);
    if (!gSDK->GetObjectVariable(hVP, ovViewportDirty, block)) {
        return true; // if unreadable, conservatively treat as needing update
    }
    block.GetBoolean(is_dirty);
    return static_cast<bool>(is_dirty);
}

std::string GetViewportDisplayName(MCObjectHandle hVP) {
    TXString tx;
    gSDK->GetObjectName(hVP, tx);
    std::string name = tx.GetStdString();
    if (!name.empty()) return name;

    // Try drawing title (ovViewportDescription = 1032) / locator (1033)
    TXString desc;
    TVariableBlock desc_block(desc);
    if (gSDK->GetObjectVariable(hVP, ovViewportDescription, desc_block)) {
        desc_block.GetTXString(desc);
        name = desc.GetStdString();
        if (!name.empty()) return name;
    }

    TXString uuid;
    if (gSDK->GetObjectUuid(hVP, uuid)) {
        name = uuid.GetStdString();
        if (!name.empty()) return name;
    }
    return "<unnamed viewport>";
}

} // namespace

// Shared with NativeCommands.mm (declared in NativeCommands.h). Must run on the main thread.
bool HasOpenDocument() {
    if (gSDK == nullptr || gSDK->GetDrawingHeader() == nullptr) {
        return false;
    }
    VectorWorks::IApplicationPtr app(VectorWorks::IID_Application);
    if (app != nullptr && app->GetDocumentsCount() == 0) {
        return false;
    }
    return true;
}

ViewportAutoUpdater& GetViewportAutoUpdater() {
    static ViewportAutoUpdater* instance = new ViewportAutoUpdater();
    return *instance;
}

ViewportAutoUpdater::~ViewportAutoUpdater() {
    Stop();
}

void ViewportAutoUpdater::Start(const std::atomic<bool>* shutting_down) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (running_) return;
    shutting_down_ = shutting_down;
    stop_requested_ = false;
    config_changed_ = false;
    running_ = true;
    timer_thread_ = std::thread(&ViewportAutoUpdater::TimerLoop, this);
}

void ViewportAutoUpdater::Stop() {
    std::thread to_join;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!running_) return;
        stop_requested_ = true;
        running_ = false;
        cv_.notify_all();
        to_join = std::move(timer_thread_);
    }
    if (to_join.joinable()) {
        to_join.join();
    }
}

std::string ViewportAutoUpdater::Configure(const nlohmann::json& params, bool& out_run_now) {
    out_run_now = false;
    if (!params.is_object()) {
        return "'params' must be a JSON object";
    }

    std::lock_guard<std::mutex> lock(mutex_);
    ViewportAutoUpdateConfig next = cfg_;

    if (params.contains("enabled") && !params["enabled"].is_null()) {
        if (!params["enabled"].is_boolean()) {
            return "Parameter 'enabled' must be a boolean";
        }
        next.enabled = params["enabled"].get<bool>();
    }

    if (params.contains("interval_sec") && !params["interval_sec"].is_null()) {
        if (!params["interval_sec"].is_number()) {
            return "Parameter 'interval_sec' must be a number";
        }
        const double v = params["interval_sec"].get<double>();
        if (!std::isfinite(v)) {
            return "Parameter 'interval_sec' must be finite";
        }
        next.interval_sec = std::clamp(v, kMinIntervalSec, kMaxIntervalSec);
    }

    if (params.contains("sheet_layer")) {
        if (params["sheet_layer"].is_null()) {
            next.sheet_layer.clear();
        } else if (params["sheet_layer"].is_string()) {
            next.sheet_layer = params["sheet_layer"].get<std::string>();
        } else {
            return "Parameter 'sheet_layer' must be a string or null";
        }
    }

    if (params.contains("uuids")) {
        if (params["uuids"].is_null()) {
            next.uuids.clear();
        } else if (params["uuids"].is_array()) {
            std::vector<std::string> parsed_uuids;
            parsed_uuids.reserve(params["uuids"].size());
            for (const auto& item : params["uuids"]) {
                if (!item.is_string()) {
                    return "Parameter 'uuids' must be an array of strings";
                }
                std::string u = item.get<std::string>();
                if (!u.empty()) parsed_uuids.push_back(std::move(u));
            }
            next.uuids = std::move(parsed_uuids);
        } else {
            return "Parameter 'uuids' must be an array of strings or null";
        }
    }

    if (params.contains("only_out_of_date") && !params["only_out_of_date"].is_null()) {
        if (!params["only_out_of_date"].is_boolean()) {
            return "Parameter 'only_out_of_date' must be a boolean";
        }
        next.only_out_of_date = params["only_out_of_date"].get<bool>();
    }

    if (params.contains("max_per_tick") && !params["max_per_tick"].is_null()) {
        if (!params["max_per_tick"].is_number_integer()) {
            return "Parameter 'max_per_tick' must be an integer";
        }
        next.max_per_tick = std::clamp(params["max_per_tick"].get<int>(), kMinMaxPerTick, kMaxMaxPerTick);
    }

    if (params.contains("redraw") && !params["redraw"].is_null()) {
        if (!params["redraw"].is_boolean()) {
            return "Parameter 'redraw' must be a boolean";
        }
        next.redraw = params["redraw"].get<bool>();
    }

    if (params.contains("run_now") && !params["run_now"].is_null()) {
        if (!params["run_now"].is_boolean()) {
            return "Parameter 'run_now' must be a boolean";
        }
        out_run_now = params["run_now"].get<bool>();
    }

    cfg_ = std::move(next);
    config_changed_ = true;
    cv_.notify_all();

    LogInfo("ViewportAutoUpdater configured: enabled=" + std::string(cfg_.enabled ? "true" : "false") +
            ", interval_sec=" + std::to_string(cfg_.interval_sec) +
            ", only_out_of_date=" + std::string(cfg_.only_out_of_date ? "true" : "false") +
            ", max_per_tick=" + std::to_string(cfg_.max_per_tick) +
            ", sheet_layer='" + cfg_.sheet_layer + "'" +
            ", uuids_count=" + std::to_string(cfg_.uuids.size()));
    return "";
}

nlohmann::json ViewportAutoUpdater::GetStateJson() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return nlohmann::json{
        {"enabled", cfg_.enabled},
        {"interval_sec", cfg_.interval_sec},
        {"sheet_layer", cfg_.sheet_layer},
        {"uuids", cfg_.uuids},
        {"only_out_of_date", cfg_.only_out_of_date},
        {"max_per_tick", cfg_.max_per_tick},
        {"redraw", cfg_.redraw},
        {"stats", {
            {"total_ticks", stats_.total_ticks},
            {"total_updated", stats_.total_updated},
            {"last_tick_ts", stats_.last_tick_ts},
            {"last_elapsed_ms", stats_.last_elapsed_ms},
            {"last_updated_names", stats_.last_updated_names},
            {"last_skipped_reason", stats_.last_skipped_reason},
        }},
    };
}

void ViewportAutoUpdater::RecordSkipped(const std::string& reason, double elapsed_ms) {
    std::lock_guard<std::mutex> lock(mutex_);
    stats_.total_ticks += 1;
    stats_.last_tick_ts = NowEpochSec();
    stats_.last_elapsed_ms = elapsed_ms;
    stats_.last_updated_names.clear();
    stats_.last_skipped_reason = reason;
}

void ViewportAutoUpdater::RunPassOnMainThread(bool check_mouse_and_modal) {
    const auto t0 = std::chrono::steady_clock::now();
    auto elapsed_ms = [&]() -> double {
        return std::chrono::duration<double, std::milli>(
                   std::chrono::steady_clock::now() - t0)
            .count();
    };

    if (check_mouse_and_modal) {
        if (NSApp != nil && [NSApp modalWindow] != nil) {
            RecordSkipped("modal_window", elapsed_ms());
            return;
        }
        if ([NSEvent pressedMouseButtons] != 0) {
            RecordSkipped("mouse_pressed", elapsed_ms());
            return;
        }
    }

    if (!HasOpenDocument()) {
        RecordSkipped("no_document", elapsed_ms());
        return;
    }

    if (gSDK->IsCurrentlyBuildingAnUndoEvent()) {
        RecordSkipped("undo_active", elapsed_ms());
        return;
    }

    ViewportAutoUpdateConfig cfg_copy;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        cfg_copy = cfg_;
    }

    // Collect target viewport handles BEFORE calling UpdateViewport to keep traversal safe.
    std::vector<MCObjectHandle> targets;
    targets.reserve(static_cast<std::size_t>(cfg_copy.max_per_tick));
    std::unordered_set<MCObjectHandle> seen;

    auto maybe_collect = [&](MCObjectHandle hVP) {
        if (!hVP || static_cast<int>(targets.size()) >= cfg_copy.max_per_tick) return;
        if (gSDK->GetObjectTypeN(hVP) != kViewportNode) return;
        if (seen.count(hVP)) return;
        if (cfg_copy.only_out_of_date && !IsViewportDirty(hVP)) return;
        seen.insert(hVP);
        targets.push_back(hVP);
    };

    if (!cfg_copy.uuids.empty()) {
        for (const auto& u : cfg_copy.uuids) {
            if (static_cast<int>(targets.size()) >= cfg_copy.max_per_tick) break;
            MCObjectHandle hVP = gSDK->GetObjectByUuid(TXString(u));
            if (!hVP || gSDK->GetObjectTypeN(hVP) != kViewportNode) continue;
            if (!cfg_copy.sheet_layer.empty()) {
                MCObjectHandle hParent = gSDK->ParentObject(hVP);
                if (!hParent || !IsSheetLayer(hParent)) continue;
                TXString lname;
                gSDK->GetObjectName(hParent, lname);
                if (lname.GetStdString() != cfg_copy.sheet_layer) continue;
            }
            maybe_collect(hVP);
        }
    } else {
        gSDK->ForEachLayerN([&](MCObjectHandle hLayer) {
            if (static_cast<int>(targets.size()) >= cfg_copy.max_per_tick) return;
            if (!IsSheetLayer(hLayer)) return;
            if (!cfg_copy.sheet_layer.empty()) {
                TXString lname;
                gSDK->GetObjectName(hLayer, lname);
                if (lname.GetStdString() != cfg_copy.sheet_layer) return;
            }
            for (MCObjectHandle hObj = gSDK->FirstMemberObj(hLayer);
                 hObj != nullptr && static_cast<int>(targets.size()) < cfg_copy.max_per_tick;
                 hObj = gSDK->NextObject(hObj))
            {
                if (gSDK->GetObjectTypeN(hObj) == kViewportNode &&
                    !gSDK->IsDesignLayerViewport(hObj))
                {
                    maybe_collect(hObj);
                }
            }
        });
    }

    // Update each target directly without UndoEventGuard, layer switching, or selection change.
    std::vector<std::string> updated_names;
    updated_names.reserve(targets.size());
    for (MCObjectHandle hVP : targets) {
        if (check_mouse_and_modal && NSApp != nil && [NSApp modalWindow] != nil) {
            break;
        }
        const std::string vp_name = GetViewportDisplayName(hVP);
        gSDK->UpdateViewport(hVP);
        updated_names.push_back(vp_name);
    }

    if (!updated_names.empty() && cfg_copy.redraw) {
        gSDK->DrawScreen(ViewRect(), true);
    }

    const double ms = elapsed_ms();
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stats_.total_ticks += 1;
        stats_.total_updated += static_cast<uint64_t>(updated_names.size());
        stats_.last_tick_ts = NowEpochSec();
        stats_.last_elapsed_ms = ms;
        stats_.last_updated_names = std::move(updated_names);
        stats_.last_skipped_reason.clear();
    }
}

void ViewportAutoUpdater::TimerLoop() {
    auto next_tick = std::chrono::steady_clock::now();
    bool has_schedule = false;

    while (true) {
        double interval_sec = 60.0;
        {
            std::unique_lock<std::mutex> lock(mutex_);
            if (stop_requested_) break;
            if (shutting_down_ && shutting_down_->load(std::memory_order_acquire)) break;

            if (!cfg_.enabled) {
                has_schedule = false;
                config_changed_ = false;
                cv_.wait(lock, [&]() {
                    return stop_requested_ ||
                           (shutting_down_ && shutting_down_->load(std::memory_order_acquire)) ||
                           cfg_.enabled;
                });
                continue;
            }

            interval_sec = cfg_.interval_sec;
            if (!has_schedule || config_changed_) {
                config_changed_ = false;
                next_tick = std::chrono::steady_clock::now() +
                            std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                                std::chrono::duration<double>(interval_sec));
                has_schedule = true;
            }

            const bool woke_early = cv_.wait_until(lock, next_tick, [&]() {
                return stop_requested_ ||
                       (shutting_down_ && shutting_down_->load(std::memory_order_acquire)) ||
                       !cfg_.enabled ||
                       config_changed_;
            });

            if (stop_requested_ ||
                (shutting_down_ && shutting_down_->load(std::memory_order_acquire))) {
                break;
            }
            if (woke_early) {
                continue;
            }
        }

        // Prevent overlapping ticks if a prior tick is still executing.
        bool expected = false;
        if (!tick_in_flight_.compare_exchange_strong(expected, true, std::memory_order_acq_rel)) {
            RecordSkipped("busy", 0.0);
            has_schedule = false;
            continue;
        }

        struct ClearInFlight {
            std::atomic<bool>& flag;
            ~ClearInFlight() { flag.store(false, std::memory_order_release); }
        } clear_guard{tick_in_flight_};

        const auto t0 = std::chrono::steady_clock::now();
        std::atomic<bool> dummy_shutdown{false};
        const std::atomic<bool>& sd = shutting_down_ ? *shutting_down_ : dummy_shutdown;

        std::string skipped_reason;
        const bool ran = TryDispatchIdleTimerTick(
            [this]() {
                this->RunPassOnMainThread(/*check_mouse_and_modal=*/true);
            },
            /*timeout_ms=*/60000,
            sd,
            skipped_reason);

        if (!ran && !skipped_reason.empty()) {
            const double ms = std::chrono::duration<double, std::milli>(
                                  std::chrono::steady_clock::now() - t0)
                                  .count();
            RecordSkipped(skipped_reason, ms);
        }

        // Reschedule interval from tick completion so slow renders never pile up.
        has_schedule = false;
    }
}

} // namespace vwmcp
