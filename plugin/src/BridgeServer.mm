#ifndef RELEASE_BLD
#define RELEASE_BLD
#endif
#include "VectorworksSDK.h"

#include "BridgeServer.h"
#include "MainThreadDispatch.h"
#include "NativeCommands.h"
#include "ViewportAutoUpdater.h"

#include <arpa/inet.h>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <fstream>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pwd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

namespace vwmcp {

namespace {

std::mutex gLogMutex;

std::string ResolveLogPath() {
    const char* home = std::getenv("HOME");
    if (!home || !home[0]) {
        if (struct passwd* pw = ::getpwuid(::getuid())) {
            home = pw->pw_dir;
        }
    }
    if (!home || !home[0]) {
        return "/tmp/VectorworksMCP.log";
    }
    std::string dir = std::string(home) + "/Library/Logs";
    ::mkdir(dir.c_str(), 0755);
    return dir + "/VectorworksMCP.log";
}

void WriteLogLine(const char* level, const std::string& msg) {
    std::lock_guard<std::mutex> lock(gLogMutex);
    static const std::string log_path = ResolveLogPath();
    std::ofstream ofs(log_path, std::ios::app);
    if (!ofs.is_open()) return;

    std::time_t t = std::time(nullptr);
    std::tm tm_buf{};
    ::localtime_r(&t, &tm_buf);
    char ts[32];
    std::strftime(ts, sizeof(ts), "%Y-%m-%d %H:%M:%S", &tm_buf);
    ofs << "[" << ts << "] [" << level << "] " << msg << "\n";
    ofs.flush();
}

int ParsePortFromEnv() {
    const char* env = std::getenv(kEnvPort);
    if (!env || !env[0]) return kDefaultPort;
    char* end = nullptr;
    long val = std::strtol(env, &end, 10);
    if (end == env || *end != '\0' || val < 1024 || val > 65535) {
        LogError(std::string("Invalid ") + kEnvPort + "='" + env + "', falling back to " +
                 std::to_string(kDefaultPort));
        return kDefaultPort;
    }
    return static_cast<int>(val);
}

// Returns true when `line` looks like an HTTP request line or header rather than an
// NDJSON request. Web browsers can reach 127.0.0.1:9878 from any page, so an HTTP
// request (whose body could hide a JSON command) must never be processed.
bool LooksLikeHttp(const std::string& line) {
    static const char* const kMethods[] = {
        "GET ", "POST ", "PUT ", "PATCH ", "DELETE ", "HEAD ", "OPTIONS ", "CONNECT ", "TRACE ", "PRI "
    };
    for (const char* m : kMethods) {
        if (line.rfind(m, 0) == 0) return true;
    }
    return line.find(" HTTP/1.") != std::string::npos || line.find(" HTTP/2") != std::string::npos;
}

// Validates one line before dispatch. Returns an empty string when the line may be
// processed, otherwise the error message to send before closing the connection.
std::string RejectReasonForLine(const std::string& line) {
    if (LooksLikeHttp(line)) {
        return "HTTP requests are not accepted on the Vectorworks bridge socket";
    }
    if (!nlohmann::json::accept(line)) {
        return "Malformed JSON request; closing connection";
    }
    return "";
}

bool SendAll(int fd, const char* data, std::size_t len, const std::atomic<bool>& shutting_down) {
    std::size_t sent = 0;
    while (sent < len) {
        if (shutting_down.load(std::memory_order_acquire)) {
            return false;
        }
        ssize_t n = ::send(fd, data + sent, len - sent, 0);
        if (n > 0) {
            sent += static_cast<std::size_t>(n);
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd pfd{};
            pfd.fd = fd;
            pfd.events = POLLOUT;
            ::poll(&pfd, 1, 50);
        } else {
            return false;
        }
    }
    return true;
}

} // namespace

void LogInfo(const std::string& msg) { WriteLogLine("INFO", msg); }
void LogError(const std::string& msg) { WriteLogLine("ERROR", msg); }

BridgeServer& GetBridgeServer() {
    static BridgeServer* instance = new BridgeServer();
    return *instance;
}

BridgeServer::~BridgeServer() {
    Stop();
}

std::string BridgeServer::DefaultRuntimeDir() const {
    std::lock_guard<std::mutex> lock(config_mutex_);
    return default_runtime_dir_;
}

bool BridgeServer::Start(const std::string& bundle_resources_dir) {
    bool expected = false;
    if (!running_.compare_exchange_strong(expected, true, std::memory_order_acq_rel)) {
        return true; // already running
    }

    shutting_down_.store(false, std::memory_order_release);

    {
        std::lock_guard<std::mutex> lock(config_mutex_);
        default_runtime_dir_ = ReadBundleRuntimeDir(bundle_resources_dir);
    }

    const int bind_port = ParsePortFromEnv();
    port_.store(bind_port, std::memory_order_release);

    if (::pipe(wake_pipe_) != 0) {
        LogError(std::string("Failed to create wake pipe: ") + std::strerror(errno));
        running_.store(false, std::memory_order_release);
        return false;
    }
    for (int i = 0; i < 2; ++i) {
        int flags = ::fcntl(wake_pipe_[i], F_GETFL, 0);
        if (flags >= 0) ::fcntl(wake_pipe_[i], F_SETFL, flags | O_NONBLOCK);
        ::fcntl(wake_pipe_[i], F_SETFD, FD_CLOEXEC);
    }

    listen_fd_ = ::socket(AF_INET, SOCK_STREAM, 0);
    if (listen_fd_ < 0) {
        LogError(std::string("socket() failed: ") + std::strerror(errno));
        ::close(wake_pipe_[0]); ::close(wake_pipe_[1]);
        wake_pipe_[0] = wake_pipe_[1] = -1;
        running_.store(false, std::memory_order_release);
        return false;
    }

    ::fcntl(listen_fd_, F_SETFD, FD_CLOEXEC);
    int opt = 1;
    ::setsockopt(listen_fd_, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    ::setsockopt(listen_fd_, SOL_SOCKET, SO_NOSIGPIPE, &opt, sizeof(opt));
    int flags = ::fcntl(listen_fd_, F_GETFL, 0);
    if (flags >= 0) ::fcntl(listen_fd_, F_SETFL, flags | O_NONBLOCK);

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK); // 127.0.0.1 ONLY
    addr.sin_port = htons(static_cast<uint16_t>(bind_port));

    if (::bind(listen_fd_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        LogError("bind(127.0.0.1:" + std::to_string(bind_port) + ") failed: " +
                 std::strerror(errno));
        ::close(listen_fd_); listen_fd_ = -1;
        ::close(wake_pipe_[0]); ::close(wake_pipe_[1]);
        wake_pipe_[0] = wake_pipe_[1] = -1;
        running_.store(false, std::memory_order_release);
        return false;
    }

    if (::listen(listen_fd_, 16) != 0) {
        LogError(std::string("listen() failed: ") + std::strerror(errno));
        ::close(listen_fd_); listen_fd_ = -1;
        ::close(wake_pipe_[0]); ::close(wake_pipe_[1]);
        wake_pipe_[0] = wake_pipe_[1] = -1;
        running_.store(false, std::memory_order_release);
        return false;
    }

    accept_thread_ = std::thread(&BridgeServer::AcceptLoop, this);
    GetViewportAutoUpdater().Start(&shutting_down_);
    LogInfo("VectorworksMCP bridge v" + std::string(kPluginVersion) +
            " listening on 127.0.0.1:" + std::to_string(bind_port) +
            " (pid=" + std::to_string(::getpid()) +
            ", runtime_dir=" + ResolveRuntimeDir(nlohmann::json::object(), DefaultRuntimeDir()) + ")");
    return true;
}

void BridgeServer::Stop() {
    if (!running_.exchange(false, std::memory_order_acq_rel)) {
        return;
    }

    shutting_down_.store(true, std::memory_order_release);
    LogInfo("VectorworksMCP bridge shutting down...");

    // Stop and join the viewport auto-update timer thread cleanly.
    GetViewportAutoUpdater().Stop();

    if (wake_pipe_[1] >= 0) {
        char b = 1;
        (void)::write(wake_pipe_[1], &b, 1);
    }

    if (listen_fd_ >= 0) {
        ::shutdown(listen_fd_, SHUT_RDWR);
    }

    // Interrupt any active client sockets so their recv/poll loops exit immediately.
    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        for (int fd : active_client_fds_) {
            ::shutdown(fd, SHUT_RDWR);
        }
    }

    if (accept_thread_.joinable()) {
        accept_thread_.join();
    }

    // Join all client handler threads so zero detached threads survive VW quit.
    std::vector<ClientWorker> to_join;
    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        to_join.swap(client_workers_);
    }
    for (auto& w : to_join) {
        if (w.thread.joinable()) w.thread.join();
    }

    if (listen_fd_ >= 0) {
        ::close(listen_fd_);
        listen_fd_ = -1;
    }
    if (wake_pipe_[0] >= 0) { ::close(wake_pipe_[0]); wake_pipe_[0] = -1; }
    if (wake_pipe_[1] >= 0) { ::close(wake_pipe_[1]); wake_pipe_[1] = -1; }

    LogInfo("VectorworksMCP bridge stopped cleanly.");
}

void BridgeServer::TrackClientFd(int fd) {
    std::lock_guard<std::mutex> lock(clients_mutex_);
    active_client_fds_.insert(fd);
}

void BridgeServer::UntrackClientFd(int fd) {
    std::lock_guard<std::mutex> lock(clients_mutex_);
    active_client_fds_.erase(fd);
}

void BridgeServer::ReapFinishedClients() {
    std::vector<ClientWorker> done;
    {
        std::lock_guard<std::mutex> lock(clients_mutex_);
        auto it = client_workers_.begin();
        while (it != client_workers_.end()) {
            if (it->finished && it->finished->load(std::memory_order_acquire)) {
                done.push_back(std::move(*it));
                it = client_workers_.erase(it);
            } else {
                ++it;
            }
        }
    }
    for (auto& w : done) {
        if (w.thread.joinable()) w.thread.join();
    }
}

void BridgeServer::AcceptLoop() {
    while (!shutting_down_.load(std::memory_order_acquire)) {
        ReapFinishedClients();

        struct pollfd pfds[2]{};
        pfds[0].fd = listen_fd_;
        pfds[0].events = POLLIN;
        pfds[1].fd = wake_pipe_[0];
        pfds[1].events = POLLIN;

        int rc = ::poll(pfds, 2, -1);
        if (rc < 0) {
            if (errno == EINTR) continue;
            LogError(std::string("AcceptLoop poll() error: ") + std::strerror(errno));
            break;
        }
        if (shutting_down_.load(std::memory_order_acquire) || (pfds[1].revents & POLLIN)) {
            break;
        }
        if (!(pfds[0].revents & POLLIN)) {
            continue;
        }

        while (!shutting_down_.load(std::memory_order_acquire)) {
            sockaddr_in peer{};
            socklen_t peer_len = sizeof(peer);
            int client_fd = ::accept(listen_fd_, reinterpret_cast<sockaddr*>(&peer), &peer_len);
            if (client_fd < 0) {
                if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                if (errno == EINTR) continue;
                break;
            }

            ::fcntl(client_fd, F_SETFD, FD_CLOEXEC);
            int opt = 1;
            ::setsockopt(client_fd, SOL_SOCKET, SO_NOSIGPIPE, &opt, sizeof(opt));
            ::setsockopt(client_fd, IPPROTO_TCP, TCP_NODELAY, &opt, sizeof(opt));
            int cflags = ::fcntl(client_fd, F_GETFL, 0);
            if (cflags >= 0) ::fcntl(client_fd, F_SETFL, cflags | O_NONBLOCK);

            TrackClientFd(client_fd);
            ReapFinishedClients();

            auto finished = std::make_shared<std::atomic<bool>>(false);
            std::lock_guard<std::mutex> lock(clients_mutex_);
            client_workers_.push_back(ClientWorker{
                finished,
                std::thread(&BridgeServer::HandleClient, this, client_fd, finished)
            });
        }
    }
}

void BridgeServer::HandleClient(int client_fd, std::shared_ptr<std::atomic<bool>> finished) {
    struct MarkDone {
        std::shared_ptr<std::atomic<bool>> flag;
        ~MarkDone() { if (flag) flag->store(true, std::memory_order_release); }
    } mark_done{finished};
    std::string buffer;
    buffer.reserve(4096);
    char chunk[16384];

    while (!shutting_down_.load(std::memory_order_acquire)) {
        struct pollfd pfds[2]{};
        pfds[0].fd = client_fd;
        pfds[0].events = POLLIN;
        pfds[1].fd = wake_pipe_[0];
        pfds[1].events = POLLIN;

        int rc = ::poll(pfds, 2, -1);
        if (rc < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (shutting_down_.load(std::memory_order_acquire) || (pfds[1].revents & POLLIN)) {
            break;
        }

        if (pfds[0].revents & (POLLIN | POLLHUP | POLLERR)) {
            ssize_t n = ::recv(client_fd, chunk, sizeof(chunk), 0);
            if (n == 0) {
                // Graceful EOF; process any trailing unterminated request if present.
                if (!buffer.empty()) {
                    const std::string reason = RejectReasonForLine(buffer);
                    std::string resp = (reason.empty()
                        ? ProcessLine(buffer)
                        : SafeDump(MakeErrorResponse("", "invalid_params", reason))) + "\n";
                    (void)SendAll(client_fd, resp.data(), resp.size(), shutting_down_);
                }
                break;
            }
            if (n < 0) {
                if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) continue;
                break;
            }

            if (buffer.size() + static_cast<std::size_t>(n) > kMaxLineBytes) {
                std::string err =
                    SafeDump(MakeErrorResponse("", "invalid_params",
                                               "Request exceeded maximum size (32 MiB)")) + "\n";
                (void)SendAll(client_fd, err.data(), err.size(), shutting_down_);
                break;
            }

            buffer.append(chunk, static_cast<std::size_t>(n));

            std::size_t nl_pos = std::string::npos;
            while ((nl_pos = buffer.find('\n')) != std::string::npos) {
                std::string line = buffer.substr(0, nl_pos);
                if (!line.empty() && line.back() == '\r') {
                    line.pop_back();
                }
                buffer.erase(0, nl_pos + 1);

                if (line.empty()) continue;

                // Close on the first line that is not a JSON request. A browser
                // POST to this port starts with HTTP header lines; without this the
                // connection stayed open and a JSON command in the body would run.
                const std::string reason = RejectReasonForLine(line);
                if (!reason.empty()) {
                    LogError("Rejected client: " + reason);
                    std::string err = SafeDump(MakeErrorResponse("", "invalid_params", reason)) + "\n";
                    (void)SendAll(client_fd, err.data(), err.size(), shutting_down_);
                    goto cleanup;
                }

                std::string resp = ProcessLine(line) + "\n";
                if (!SendAll(client_fd, resp.data(), resp.size(), shutting_down_)) {
                    goto cleanup;
                }
            }
        }
    }

cleanup:
    UntrackClientFd(client_fd);
    ::close(client_fd);
}

std::string BridgeServer::ProcessLine(const std::string& line) {
    const auto t0 = std::chrono::steady_clock::now();
    auto elapsed_ms = [&]() -> double {
        return std::chrono::duration<double, std::milli>(
                   std::chrono::steady_clock::now() - t0)
            .count();
    };

    std::string id;
    try {
        nlohmann::json req;
        try {
            req = nlohmann::json::parse(line);
        } catch (const std::exception& ex) {
            return SafeDump(MakeErrorResponse(
                "", "invalid_params",
                std::string("Malformed JSON request: ") + ex.what(),
                "", "", "", elapsed_ms()));
        }

        if (!req.is_object()) {
            return SafeDump(MakeErrorResponse(
                "", "invalid_params", "Request must be a JSON object",
                "", "", "", elapsed_ms()));
        }

        if (req.contains("id") && !req["id"].is_null()) {
            if (req["id"].is_string()) id = req["id"].get<std::string>();
            else id = SafeDump(req["id"]);
        }

        if (!req.contains("method") || !req["method"].is_string()) {
            return SafeDump(MakeErrorResponse(
                id, "invalid_params", "Missing or non-string 'method' field",
                "", "", "", elapsed_ms()));
        }

        const std::string method = req["method"].get<std::string>();
        nlohmann::json params = nlohmann::json::object();
        if (req.contains("params") && !req["params"].is_null()) {
            if (!req["params"].is_object()) {
                return SafeDump(MakeErrorResponse(
                    id, "invalid_params", "'params' must be a JSON object",
                    "", "", "", elapsed_ms()));
            }
            params = req["params"];
        }

        int timeout_ms = kDefaultTimeoutMs;
        if (req.contains("timeout_ms") && req["timeout_ms"].is_number_integer()) {
            timeout_ms = ClampTimeoutMs(req["timeout_ms"].get<int>());
        }

        const std::string bundle_rt = DefaultRuntimeDir();

        // Fast-path `ping` directly on the server thread so health checks never block
        // on modal dialogs or active undo transactions.
        if (method == "ping") {
            nlohmann::json res = {
                {"pong", true},
                {"protocol_version", kProtocolVersion},
                {"plugin_version", kPluginVersion},
                {"port", Port()},
                {"pid", static_cast<int>(::getpid())},
                {"vw_runtime_dir", ResolveRuntimeDir(params, bundle_rt)},
            };
            return SafeDump(MakeSuccessResponse(id, std::move(res), "", "", elapsed_ms()));
        }

        // Fast-path `get_viewport_auto_update` directly on the server thread so
        // checking status never blocks on modal dialogs.
        if (method == "get_viewport_auto_update") {
            return SafeDump(MakeSuccessResponse(
                id, GetViewportAutoUpdater().GetStateJson(), "", "", elapsed_ms()));
        }

        // Configure viewport auto-update; if `run_now` is false (default), return
        // immediately on the server thread so disabling/updating never blocks.
        // If `run_now` is true, run an immediate pass on the main thread first.
        if (method == "set_viewport_auto_update") {
            bool run_now = false;
            std::string cfg_err = GetViewportAutoUpdater().Configure(params, run_now);
            if (!cfg_err.empty()) {
                return SafeDump(MakeErrorResponse(
                    id, "invalid_params", cfg_err, "", "", "", elapsed_ms()));
            }
            if (!run_now) {
                return SafeDump(MakeSuccessResponse(
                    id, GetViewportAutoUpdater().GetStateJson(), "", "", elapsed_ms()));
            }
            CommandResult outcome = DispatchToMainThread(
                []() -> CommandResult {
                    GetViewportAutoUpdater().RunPassOnMainThread(/*check_mouse_and_modal=*/false);
                    return CommandResult::Success(GetViewportAutoUpdater().GetStateJson());
                },
                timeout_ms,
                shutting_down_,
                /*require_idle=*/true);
            if (outcome.ok) {
                return SafeDump(MakeSuccessResponse(
                    id, std::move(outcome.result), outcome.stdout_str, outcome.stderr_str, elapsed_ms()));
            }
            return SafeDump(MakeErrorResponse(
                id,
                outcome.error_code.empty() ? "internal" : outcome.error_code,
                outcome.error_message,
                outcome.error_traceback,
                outcome.stdout_str,
                outcome.stderr_str,
                elapsed_ms()));
        }

        CommandResult outcome = DispatchToMainThread(
            [method, params, bundle_rt]() -> CommandResult {
                return ExecuteNativeCommandOnMainThread(method, params, bundle_rt);
            },
            timeout_ms,
            shutting_down_,
            /*require_idle=*/true);

        if (outcome.ok) {
            return SafeDump(MakeSuccessResponse(
                id,
                std::move(outcome.result),
                outcome.stdout_str,
                outcome.stderr_str,
                elapsed_ms()));
        }

        return SafeDump(MakeErrorResponse(
            id,
            outcome.error_code.empty() ? "internal" : outcome.error_code,
            outcome.error_message,
            outcome.error_traceback,
            outcome.stdout_str,
            outcome.stderr_str,
            elapsed_ms()));
    } catch (const std::exception& ex) {
        LogError(std::string("Unhandled exception in ProcessLine: ") + ex.what());
        return SafeDump(MakeErrorResponse(
            id, "internal",
            std::string("Internal bridge error: ") + ex.what(),
            "", "", "", elapsed_ms()));
    } catch (...) {
        LogError("Unhandled unknown exception in ProcessLine");
        return SafeDump(MakeErrorResponse(
            id, "internal", "Internal unknown bridge error",
            "", "", "", elapsed_ms()));
    }
}

} // namespace vwmcp
