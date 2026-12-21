#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "JsonProtocol.h"
#include "MainThreadDispatch.h"

namespace vwmcp {

struct ViewportAutoUpdateConfig {
    bool enabled{false};
    double interval_sec{60.0};        // clamped [5.0, 3600.0]
    std::string sheet_layer;          // empty = all sheet layers
    std::vector<std::string> uuids;   // empty = all viewports on matching sheet layers
    bool only_out_of_date{true};      // check ovViewportDirty (1004)
    int max_per_tick{20};             // clamped [1, 200]
    bool redraw{true};
};

struct ViewportAutoUpdateStats {
    uint64_t total_ticks{0};
    uint64_t total_updated{0};
    double last_tick_ts{0.0};         // epoch seconds
    double last_elapsed_ms{0.0};
    std::vector<std::string> last_updated_names;
    std::string last_skipped_reason;  // "" or modal_window|mouse_pressed|undo_active|no_document|busy
};

class ViewportAutoUpdater {
public:
    ViewportAutoUpdater() = default;
    ~ViewportAutoUpdater();

    ViewportAutoUpdater(const ViewportAutoUpdater&) = delete;
    ViewportAutoUpdater& operator=(const ViewportAutoUpdater&) = delete;

    // Starts the background timer thread (sleeps with zero CPU while enabled == false).
    void Start(const std::atomic<bool>* shutting_down);

    // Wakes and joins the background timer thread cleanly. Idempotent.
    void Stop();

    // Validates and updates config from JSON params. Does NOT execute a tick.
    // Returns error message on invalid_params, or empty string on success.
    std::string Configure(const nlohmann::json& params, bool& out_run_now);

    // Returns current config + stats JSON snapshot (thread-safe).
    nlohmann::json GetStateJson() const;

    // Executes one viewport update pass DIRECTLY on Vectorworks's main thread.
    // Caller MUST already be on the main thread (used by run_now=true and timer ticks).
    // Performs all doc/modal/mouse/undo safety checks and records stats.
    void RunPassOnMainThread(bool check_mouse_and_modal);

private:
    void TimerLoop();
    void RecordSkipped(const std::string& reason, double elapsed_ms);

    mutable std::mutex mutex_;
    std::condition_variable cv_;
    bool running_{false};
    bool stop_requested_{false};
    bool config_changed_{false};

    ViewportAutoUpdateConfig cfg_;
    ViewportAutoUpdateStats stats_;

    const std::atomic<bool>* shutting_down_{nullptr};
    std::atomic<bool> tick_in_flight_{false};
    std::thread timer_thread_;
};

ViewportAutoUpdater& GetViewportAutoUpdater();

} // namespace vwmcp
