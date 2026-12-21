import AppKit
import Foundation
import WebKit

// MARK: - Monochrome Splash View

final class SplashView: NSView {
    private let statusLabel = NSTextField(labelWithString: "Starting D/DOCK Studio Panel…")
    private let spinner = NSProgressIndicator()

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 0.055, green: 0.055, blue: 0.055, alpha: 1.0).cgColor

        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false

        let mark = NSTextField(labelWithString: "D/DOCK.AI")
        mark.font = NSFont.systemFont(ofSize: 28, weight: .bold)
        mark.textColor = .white
        mark.alignment = .center

        let sub = NSTextField(labelWithString: "APPLIED IMAGINATION")
        sub.font = NSFont.systemFont(ofSize: 10, weight: .medium)
        sub.textColor = NSColor(white: 0.55, alpha: 1.0)
        sub.alignment = .center

        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.appearance = NSAppearance(named: .darkAqua)
        spinner.startAnimation(nil)

        statusLabel.font = NSFont.systemFont(ofSize: 12, weight: .regular)
        statusLabel.textColor = NSColor(white: 0.65, alpha: 1.0)
        statusLabel.alignment = .center

        stack.addArrangedSubview(mark)
        stack.addArrangedSubview(sub)
        stack.addArrangedSubview(spinner)
        stack.addArrangedSubview(statusLabel)

        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor)
        ])
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func setStatus(_ text: String) {
        DispatchQueue.main.async { [weak self] in
            self?.statusLabel.stringValue = text
        }
    }
}

// MARK: - App Delegate

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate,
    WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate
{
    private var window: NSWindow!
    private var webView: WKWebView!
    private var splashView: SplashView!
    private var serverProcess: Process?
    private var logHandle: FileHandle?
    private var didSpawnServer = false

    private let port: Int = {
        if let raw = ProcessInfo.processInfo.environment["VW_MCP_UI_PORT"],
           let val = Int(raw.trimmingCharacters(in: .whitespaces)),
           val >= 1 && val <= 65535 {
            return val
        }
        return 8766
    }()

    private var appURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }
    private var appVersion: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "3.11.0"
    }
    private var homeURL: URL { FileManager.default.homeDirectoryForCurrentUser }
    private var stateDir: URL { homeURL.appendingPathComponent(".vectorworks-mcp") }
    private var serverDir: URL { stateDir.appendingPathComponent("server") }
    private var serverBin: URL { serverDir.appendingPathComponent(".venv/bin/vectorworks-mcp") }
    private var runtimeDir: URL { stateDir.appendingPathComponent("vw_runtime") }
    private var installedVerFile: URL { stateDir.appendingPathComponent("installed-version.txt") }
    private var logDir: URL { stateDir.appendingPathComponent("logs") }
    private var logFile: URL { logDir.appendingPathComponent("studio-panel.log") }
    private var pidFile: URL { stateDir.appendingPathComponent("studio-panel.pid") }
    private var embeddedPayload: URL? {
        guard let res = Bundle.main.resourceURL else { return nil }
        let p = res.appendingPathComponent("payload")
        return FileManager.default.fileExists(atPath: p.path) ? p : nil
    }

    // MARK: Lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenuBar()
        buildMainWindow()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.bootstrapAndLoad()
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopManagedServer()
    }

    // MARK: UI Setup

    private func buildMenuBar() {
        let mainMenu = NSMenu()

        // App menu
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About D-DOCK Studio Panel", action: #selector(showAbout), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Reload", action: #selector(reloadPage), keyEquivalent: "r")
        appMenu.addItem(withTitle: "Zoom In", action: #selector(zoomIn), keyEquivalent: "+")
        appMenu.addItem(withTitle: "Zoom Out", action: #selector(zoomOut), keyEquivalent: "-")
        appMenu.addItem(withTitle: "Actual Size", action: #selector(zoomReset), keyEquivalent: "0")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide D-DOCK Studio Panel", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit D-DOCK Studio Panel", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        // Edit menu (essential for Cmd+C/V/X/A/Z in text inputs & schedules)
        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        // View menu
        let viewItem = NSMenuItem()
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "Reload Page", action: #selector(reloadPage), keyEquivalent: "r")
        viewMenu.addItem(withTitle: "Toggle Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f").keyEquivalentModifierMask = [.command, .control]
        viewItem.submenu = viewMenu
        mainMenu.addItem(viewItem)

        // Window menu
        let winItem = NSMenuItem()
        let winMenu = NSMenu(title: "Window")
        winMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        winMenu.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = winMenu
        mainMenu.addItem(winItem)

        NSApp.mainMenu = mainMenu
        NSApp.windowsMenu = winMenu
    }

    private func buildMainWindow() {
        let contentRect = NSRect(x: 0, y: 0, width: 1440, height: 920)
        window = NSWindow(
            contentRect: contentRect,
            // No .fullSizeContentView: the web view would extend under the title bar
            // and swallow the mouse events, so the window could not be dragged.
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "D/DOCK Studio Panel"
        window.titleVisibility = .visible
        window.titlebarAppearsTransparent = true
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(srgbRed: 0.055, green: 0.055, blue: 0.055, alpha: 1.0)
        window.minSize = NSSize(width: 980, height: 680)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("DDOCKStudioPanelMainWindow")

        let container = NSView(frame: contentRect)
        container.autoresizingMask = [.width, .height]
        container.wantsLayer = true
        container.layer?.backgroundColor = NSColor(srgbRed: 0.055, green: 0.055, blue: 0.055, alpha: 1.0).cgColor

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")
        config.preferences.javaScriptCanOpenWindowsAutomatically = false

        webView = WKWebView(frame: contentRect, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.isHidden = true
        if #available(macOS 13.3, *) {
            webView.isInspectable = true
        }

        splashView = SplashView(frame: contentRect)
        splashView.autoresizingMask = [.width, .height]

        container.addSubview(webView)
        container.addSubview(splashView)
        window.contentView = container
    }

    // MARK: Actions

    @objc private func reloadPage() {
        if webView.url != nil {
            webView.reload()
        } else {
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                self?.bootstrapAndLoad()
            }
        }
    }

    @objc private func zoomIn() { webView.pageZoom = min(webView.pageZoom + 0.1, 2.0) }
    @objc private func zoomOut() { webView.pageZoom = max(webView.pageZoom - 0.1, 0.6) }
    @objc private func zoomReset() { webView.pageZoom = 1.0 }

    @objc private func showAbout() {
        let alert = NSAlert()
        alert.messageText = "D/DOCK Studio Panel"
        alert.informativeText = "Version \(appVersion)\nApplied Imagination · Vectorworks 2026 Live Bridge\n\nLocal server: \(appURL.absoluteString)\nLogs: \(logFile.path)"
        alert.alertStyle = .informational
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    // MARK: Bootstrap & Server Lifecycle

    private func bootstrapAndLoad() {
        // 1. If a Studio Panel server is already listening on this port, attach right away
        if isServerReachable() {
            loadWebView()
            return
        }

        // 2. If bundled payload exists and server isn't installed (or version changed), offer auto-install
        let fm = FileManager.default
        let binExists = fm.isExecutableFile(atPath: serverBin.path)
        let installedVer = (try? String(contentsOf: installedVerFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let needsInstall = !binExists || (!installedVer.isEmpty && installedVer != appVersion)

        if let payload = embeddedPayload, needsInstall {
            var proceed = false
            DispatchQueue.main.sync {
                let alert = NSAlert()
                if !binExists {
                    alert.messageText = "Install D/DOCK Studio Panel v\(appVersion)?"
                    alert.informativeText = "First-time setup will install the Vectorworks 2026 plug-in, runtime, and local Studio Panel server into ~/.vectorworks-mcp."
                } else {
                    alert.messageText = "Update D/DOCK Studio Panel to v\(appVersion)?"
                    alert.informativeText = "Installed version is v\(installedVer). Your saved schedule drafts and studio profiles will be preserved."
                }
                alert.addButton(withTitle: "Install")
                alert.addButton(withTitle: "Cancel")
                proceed = (alert.runModal() == .alertFirstButtonReturn)
            }
            if !proceed {
                DispatchQueue.main.async { NSApp.terminate(nil) }
                return
            }
            splashView.setStatus("Installing Vectorworks 2026 plug-in & server…")
            if !installEmbeddedPayload(from: payload) {
                return
            }
        } else if !binExists {
            showFatalAlert(
                title: "D/DOCK Studio Panel Not Installed",
                message: "Run 'bash scripts/install.sh' from the repo folder or open the downloadable .dmg installer first."
            )
            return
        }

        // 3. Start managed local Studio Panel server
        splashView.setStatus("Starting local Studio Panel server…")
        guard startManagedServer() else { return }

        // 4. Wait until HTTP server responds
        for _ in 0..<80 {
            if isServerReachable() {
                loadWebView()
                return
            }
            if let proc = serverProcess, !proc.isRunning {
                break
            }
            Thread.sleep(forTimeInterval: 0.25)
        }

        showFatalAlert(
            title: "Server Failed to Start",
            message: "Could not reach \(appURL.absoluteString). Check the log at:\n\(logFile.path)"
        )
    }

    private func isServerReachable() -> Bool {
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        var req = URLRequest(url: appURL)
        req.timeoutInterval = 1.0
        req.httpMethod = "GET"
        let task = URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode >= 200 && http.statusCode < 500 {
                ok = true
            }
            sem.signal()
        }
        task.resume()
        _ = sem.wait(timeout: .now() + 1.5)
        return ok
    }

    private func startManagedServer() -> Bool {
        do {
            try FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true)
            if !FileManager.default.fileExists(atPath: logFile.path) {
                FileManager.default.createFile(atPath: logFile.path, contents: nil)
            }
            let handle = try FileHandle(forWritingTo: logFile)
            handle.seekToEndOfFile()
            let stamp = ISO8601DateFormatter().string(from: Date())
            if let data = "\n=== D-DOCK Studio Panel.app v\(appVersion) started (\(stamp)) ===\n".data(using: .utf8) {
                handle.write(data)
            }
            logHandle = handle

            let proc = Process()
            proc.executableURL = serverBin
            proc.arguments = ["--ui", "--no-browser", "--ui-port", String(port)]
            proc.standardOutput = handle
            proc.standardError = handle
            var env = ProcessInfo.processInfo.environment
            let basePath = "/opt/homebrew/bin:/usr/local/bin:\(homeURL.path)/.local/bin:\(homeURL.path)/.cargo/bin"
            env["PATH"] = "\(basePath):\(env["PATH"] ?? "/usr/bin:/bin")"
            proc.environment = env

            try proc.run()
            serverProcess = proc
            didSpawnServer = true
            try? "\(proc.processIdentifier)\n".write(to: pidFile, atomically: true, encoding: .utf8)
            return true
        } catch {
            showFatalAlert(
                title: "Failed to Launch Server",
                message: "\(error.localizedDescription)\n\nLog: \(logFile.path)"
            )
            return false
        }
    }

    private func stopManagedServer() {
        if didSpawnServer, let proc = serverProcess, proc.isRunning {
            proc.terminate()
            proc.waitUntilExit()
            try? FileManager.default.removeItem(at: pidFile)
        }
        serverProcess = nil
        didSpawnServer = false
        try? logHandle?.close()
        logHandle = nil
    }

    private func installEmbeddedPayload(from payload: URL) -> Bool {
        let script = """
        set -euo pipefail
        export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
        PAYLOAD="$1"
        VER="$2"
        STATE_DIR="$HOME/.vectorworks-mcp"
        LOG_DIR="$STATE_DIR/logs"
        LOG_FILE="$LOG_DIR/studio-panel.log"
        mkdir -p "$LOG_DIR"
        /usr/bin/xattr -dr com.apple.quarantine "$PAYLOAD" 2>/dev/null || true

        vw_user_folder() {
          local raw
          raw="$(defaults read net.nemetschek.vectorworks.2026 "NNA User Folder" 2>/dev/null || true)"
          if [[ "$raw" == file://* ]]; then
            raw="${raw#file://}"
            raw="${raw#localhost}"
            raw="$(printf '%b' "${raw//%/\\x}")"
          fi
          raw="${raw%/}"
          printf '%s' "${raw:-$HOME/Library/Application Support/Vectorworks/2026}"
        }

        if ! command -v uv >/dev/null 2>&1; then
          /usr/bin/curl -LsSf https://astral.sh/uv/install.sh | sh >> "$LOG_FILE" 2>&1
          export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        fi

        PLUGINS_DIR="$(vw_user_folder)/Plug-ins"
        mkdir -p "$PLUGINS_DIR"
        rm -rf "$PLUGINS_DIR/VectorworksMCP.vwlibrary"
        /usr/bin/ditto "$PAYLOAD/VectorworksMCP.vwlibrary" "$PLUGINS_DIR/VectorworksMCP.vwlibrary"
        /usr/bin/xattr -dr com.apple.quarantine "$PLUGINS_DIR/VectorworksMCP.vwlibrary" 2>/dev/null || true

        mkdir -p "$STATE_DIR"
        rm -rf "$STATE_DIR/vw_runtime"
        /usr/bin/ditto "$PAYLOAD/vw_runtime" "$STATE_DIR/vw_runtime"

        mkdir -p "$STATE_DIR/server"
        rm -rf "$STATE_DIR/server/src" "$STATE_DIR/server/pyproject.toml" "$STATE_DIR/server/uv.lock"
        cp "$PAYLOAD/mcp_server/pyproject.toml" "$STATE_DIR/server/pyproject.toml"
        if [[ -f "$PAYLOAD/mcp_server/uv.lock" ]]; then
          cp "$PAYLOAD/mcp_server/uv.lock" "$STATE_DIR/server/uv.lock"
        fi
        /usr/bin/ditto "$PAYLOAD/mcp_server/src" "$STATE_DIR/server/src"
        (cd "$STATE_DIR/server" && uv sync --no-dev --extra excel --no-editable --reinstall-package vectorworks-mcp) >> "$LOG_FILE" 2>&1
        printf '%s\\n' "$VER" > "$STATE_DIR/installed-version.txt"
        """

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/bash")
        proc.arguments = ["-c", script, "ddock-install", payload.path, appVersion]
        do {
            try proc.run()
            proc.waitUntilExit()
            if proc.terminationStatus != 0 {
                showFatalAlert(
                    title: "Setup Failed",
                    message: "Installation exited with code \(proc.terminationStatus). Check:\n\(logFile.path)"
                )
                return false
            }
            return true
        } catch {
            showFatalAlert(title: "Setup Failed", message: error.localizedDescription)
            return false
        }
    }

    private func loadWebView() {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.webView.load(URLRequest(url: self.appURL))
        }
    }

    private func showFatalAlert(title: String, message: String) {
        DispatchQueue.main.async {
            let alert = NSAlert()
            alert.messageText = title
            alert.informativeText = message
            alert.alertStyle = .warning
            alert.addButton(withTitle: "Quit")
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    // MARK: WKNavigationDelegate

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.isHidden = false
        splashView.isHidden = true
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        // Keep local Studio Panel inside the native window; send external links to default browser
        if let scheme = url.scheme, (scheme == "http" || scheme == "https") {
            let host = url.host ?? ""
            if host != "127.0.0.1" && host != "localhost" {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disp = http.value(forHTTPHeaderField: "Content-Disposition"),
           disp.lowercased().contains("attachment") {
            decisionHandler(.download)
            return
        }
        if !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    // MARK: WKDownloadDelegate (exports: .xlsx, .csv, .json, .pdf, .svg)

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename.isEmpty ? "export" : suggestedFilename
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.beginSheetModal(for: window) { resp in
            completionHandler(resp == .OK ? panel.url : nil)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        let alert = NSAlert()
        alert.messageText = "Download Failed"
        alert.informativeText = error.localizedDescription
        alert.alertStyle = .warning
        alert.beginSheetModal(for: window)
    }

    // MARK: WKUIDelegate (file upload, JS alerts/confirms/prompts, target=_blank)

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if let host = url.host, host == "127.0.0.1" || host == "localhost" {
                webView.load(navigationAction.request)
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { resp in
            completionHandler(resp == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = "D/DOCK Studio Panel"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "D/DOCK Studio Panel"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { resp in
            completionHandler(resp == .alertFirstButtonReturn)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        input.stringValue = defaultText ?? ""
        alert.accessoryView = input
        alert.beginSheetModal(for: window) { resp in
            completionHandler(resp == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }
}

// MARK: - Entry Point

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
