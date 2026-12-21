#pragma once

#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_set>
#include <vector>

#include "JsonProtocol.h"

namespace vwmcp {

class BridgeServer {
public:
    BridgeServer() = default;
    ~BridgeServer();

    BridgeServer(const BridgeServer&) = delete;
    BridgeServer& operator=(const BridgeServer&) = delete;

    // Starts the loopback TCP server on 127.0.0.1:<port> (from VW_MCP_PORT or 9878).
    // Safe to call once from IObjUpdateSupport::Init.
    bool Start(const std::string& bundle_resources_dir);

    // Stops the server, closes listening and active client sockets, and joins
    // all worker threads cleanly. Idempotent.
    void Stop();

    int Port() const { return port_.load(std::memory_order_acquire); }
    std::string DefaultRuntimeDir() const;

private:
    struct ClientWorker {
        std::shared_ptr<std::atomic<bool>> finished;
        std::thread thread;
    };

    void AcceptLoop();
    void HandleClient(int client_fd, std::shared_ptr<std::atomic<bool>> finished);
    void ReapFinishedClients();
    std::string ProcessLine(const std::string& line);
    void TrackClientFd(int fd);
    void UntrackClientFd(int fd);

    std::atomic<bool> running_{false};
    std::atomic<bool> shutting_down_{false};
    std::atomic<int>  port_{kDefaultPort};

    int listen_fd_{-1};
    int wake_pipe_[2]{-1, -1};

    std::string default_runtime_dir_;
    mutable std::mutex config_mutex_;

    std::thread accept_thread_;

    std::mutex clients_mutex_;
    std::unordered_set<int> active_client_fds_;
    std::vector<ClientWorker> client_workers_;
};

// Process-wide singleton accessor used by ModuleMain / CMCPBridgeSupport.
BridgeServer& GetBridgeServer();

} // namespace vwmcp
