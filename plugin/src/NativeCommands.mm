#ifndef RELEASE_BLD
#define RELEASE_BLD
#endif
#include "VectorworksSDK.h"

#import <Cocoa/Cocoa.h>

#include "NativeCommands.h"
#include "ViewportAutoUpdater.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <pwd.h>
#include <sstream>
#include <string>
#include <sys/stat.h>
#include <unordered_map>
#include <vector>
#include <unistd.h>

namespace vwmcp {

namespace {

std::atomic<uint64_t> gTempCounter{0};

std::string Trim(const std::string& s) {
    std::size_t a = 0;
    while (a < s.size() && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
    std::size_t b = s.size();
    while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
    return s.substr(a, b - a);
}

std::string ParentDir(const std::string& path) {
    std::string p = path;
    while (p.size() > 1 && p.back() == '/') p.pop_back();
    const std::size_t slash = p.find_last_of('/');
    if (slash == std::string::npos) return "";
    if (slash == 0) return "/";
    return p.substr(0, slash);
}

std::string Base64Encode(const std::string& input) {
    static constexpr char kTable[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve(((input.size() + 2) / 3) * 4);
    const auto* bytes = reinterpret_cast<const unsigned char*>(input.data());
    const std::size_t len = input.size();
    for (std::size_t i = 0; i < len; i += 3) {
        uint32_t v = static_cast<uint32_t>(bytes[i]) << 16;
        if (i + 1 < len) v |= static_cast<uint32_t>(bytes[i + 1]) << 8;
        if (i + 2 < len) v |= static_cast<uint32_t>(bytes[i + 2]);
        out.push_back(kTable[(v >> 18) & 0x3F]);
        out.push_back(kTable[(v >> 12) & 0x3F]);
        out.push_back((i + 1 < len) ? kTable[(v >> 6) & 0x3F] : '=');
        out.push_back((i + 2 < len) ? kTable[v & 0x3F] : '=');
    }
    return out;
}

std::string MergeOutput(const std::string& primary, const std::string& secondary) {
    if (primary.empty()) return secondary;
    if (secondary.empty() || secondary == primary) return primary;
    if (primary.find(secondary) != std::string::npos) return primary;
    if (secondary.find(primary) != std::string::npos) return secondary;
    if (primary.back() == '\n') return primary + secondary;
    return primary + "\n" + secondary;
}

bool OptBool(const nlohmann::json& obj, const char* key, bool def_val, bool& out_val, std::string& err) {
    if (!obj.contains(key) || obj[key].is_null()) {
        out_val = def_val;
        return true;
    }
    if (!obj[key].is_boolean()) {
        err = std::string("Parameter '") + key + "' must be a boolean";
        return false;
    }
    out_val = obj[key].get<bool>();
    return true;
}

bool OptInt(const nlohmann::json& obj, const char* key, int def_val, int& out_val, std::string& err) {
    if (!obj.contains(key) || obj[key].is_null()) {
        out_val = def_val;
        return true;
    }
    if (!obj[key].is_number_integer()) {
        err = std::string("Parameter '") + key + "' must be an integer";
        return false;
    }
    out_val = obj[key].get<int>();
    return true;
}

bool OptString(const nlohmann::json& obj, const char* key, const std::string& def_val, std::string& out_val, std::string& err) {
    if (!obj.contains(key) || obj[key].is_null()) {
        out_val = def_val;
        return true;
    }
    if (!obj[key].is_string()) {
        err = std::string("Parameter '") + key + "' must be a string";
        return false;
    }
    out_val = obj[key].get<std::string>();
    return true;
}

std::string ToLowerAscii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

struct ScopedTempFile {
    std::string path;
    ScopedTempFile() = default;
    ~ScopedTempFile() {
        if (!path.empty()) ::unlink(path.c_str());
    }
    ScopedTempFile(const ScopedTempFile&) = delete;
    ScopedTempFile& operator=(const ScopedTempFile&) = delete;

    bool Create(const char* prefix = "/tmp/vw_mcp_") {
        std::string tmpl = std::string(prefix) + "XXXXXX";
        std::vector<char> buf(tmpl.begin(), tmpl.end());
        buf.push_back('\0');
        int fd = ::mkstemp(buf.data());
        if (fd < 0) return false;
        ::fchmod(fd, 0600);
        ::close(fd);
        path.assign(buf.data());
        return true;
    }
};

bool WriteFileAll(const std::string& path, const std::string& data) {
    std::ofstream ofs(path, std::ios::binary | std::ios::trunc);
    if (!ofs.is_open()) return false;
    ofs.write(data.data(), static_cast<std::streamsize>(data.size()));
    ofs.flush();
    return ofs.good();
}

bool ReadFileAll(const std::string& path, std::string& out) {
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs.is_open()) return false;
    std::ostringstream oss;
    oss << ifs.rdbuf();
    out = oss.str();
    return true;
}

bool HasPngMagic(const std::string& bytes) {
    static constexpr unsigned char kPng[8] = {0x89, 'P', 'N', 'G', 0x0D, 0x0A, 0x1A, 0x0A};
    if (bytes.size() < 8) return false;
    for (int i = 0; i < 8; ++i) {
        if (static_cast<unsigned char>(bytes[static_cast<std::size_t>(i)]) != kPng[i]) return false;
    }
    return true;
}

bool HasJpegMagic(const std::string& bytes) {
    return bytes.size() >= 3 &&
           static_cast<unsigned char>(bytes[0]) == 0xFF &&
           static_cast<unsigned char>(bytes[1]) == 0xD8 &&
           static_cast<unsigned char>(bytes[2]) == 0xFF;
}

bool ConvertImageBytesToPng(const std::string& input, std::string& out_png) {
    @autoreleasepool {
        NSData* data = [NSData dataWithBytes:input.data() length:input.size()];
        if (!data) return false;
        NSBitmapImageRep* rep = [NSBitmapImageRep imageRepWithData:data];
        if (!rep) return false;
        NSData* png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!png || [png length] == 0) return false;
        out_png.assign(reinterpret_cast<const char*>([png bytes]), [png length]);
        return true;
    }
}

// RAII guard for Vectorworks's internal script error dialog suppression variable (9876).
struct SuppressVSErrorsGuard {
    bool active{false};
    Boolean prev_{false};
    SuppressVSErrorsGuard() {
        if (gSDK != nullptr) {
            gSDK->GetProgramVariable(9876, &prev_);
            Boolean suppress = true;
            gSDK->SetProgramVariable(9876, &suppress);
            active = true;
        }
    }
    ~SuppressVSErrorsGuard() {
        if (active && gSDK != nullptr) {
            gSDK->SetProgramVariable(9876, &prev_);
        }
    }
};

// RAII guard for wrapping a mutating operation in a single named Vectorworks Undo event.
// With enable == false no undo event is started, but a script that creates objects or changes
// layers can make Vectorworks start one itself and leave it open; every later MCP command is
// then refused as "busy" until a menu command runs. If no event was open before and one is
// open afterwards, the guard ends it, so the change becomes its own undo step.
struct UndoEventGuard {
    bool started{false};
    bool watch_leftover{false};
    UndoEventGuard(bool enable, const std::string& undo_name) {
        if (gSDK == nullptr) return;
        const bool building = gSDK->IsCurrentlyBuildingAnUndoEvent();
        if (enable && !building) {
            gSDK->SetUndoMethod(kUndoSwapObjects);
            gSDK->NameUndoEvent(TXString(undo_name));
            started = true;
        } else if (!enable && !building) {
            watch_leftover = true;
        }
    }
    ~UndoEventGuard() {
        if (gSDK == nullptr) return;
        if (started || (watch_leftover && gSDK->IsCurrentlyBuildingAnUndoEvent())) {
            gSDK->EndUndoEvent();
        }
    }
};

// RAII cleanup for IPythonScriptEngine repository keys.
struct RepoKeyCleanup {
    VectorWorks::Scripting::IPythonScriptEngine* py{nullptr};
    std::vector<std::string> keys;
    ~RepoKeyCleanup() {
        if (!py) return;
        for (const auto& k : keys) {
            py->Repository_RemoveValue(TXString(k));
        }
    }
};

bool ApplyView(const std::string& view, std::string& err_msg) {
    if (view == "top_plan") {
        MCObjectHandle hLayer = gSDK->GetActiveLayer();
        if (!hLayer) {
            err_msg = "No active layer available";
            return false;
        }
        gSDK->SetProjection(hLayer, projectionPlan, false, false);
        return true;
    }

    static const std::unordered_map<std::string, TStandardView> kViewMap = {
        {"top",            standardViewTop},
        {"front",          standardViewFront},
        {"back",           standardViewBack},
        {"left",           standardViewLeft},
        {"right",          standardViewRight},
        {"bottom",         standardViewBottom},
        {"right_iso",      standardViewRightIso},
        {"left_iso",       standardViewLeftIso},
        {"right_rear_iso", standardViewRightRearIso},
        {"left_rear_iso",  standardViewLeftRearIso},
    };

    auto it = kViewMap.find(view);
    if (it == kViewMap.end()) {
        err_msg = "Invalid view '" + view +
                  "'. Expected one of: top_plan, top, front, back, left, right, bottom, "
                  "right_iso, left_iso, right_rear_iso, left_rear_iso";
        return false;
    }

    gSDK->SetCurrentView(it->second, false);
    return true;
}

bool ApplyRenderMode(const std::string& mode, std::string& err_msg) {
    static const std::unordered_map<std::string, TRenderMode> kModeMap = {
        {"wireframe",          renderWireFrame},
        {"shaded",             renderOpenGL},
        {"hidden_line",        renderFinalHiddenLine},
        {"dashed_hidden_line", renderDashedHiddenLine},
        {"fast_renderworks",   renderFastRenderWorks},
        {"final_renderworks",  renderFinalRenderWorks},
    };

    auto it = kModeMap.find(mode);
    if (it == kModeMap.end()) {
        err_msg = "Invalid render mode '" + mode +
                  "'. Expected one of: wireframe, shaded, hidden_line, dashed_hidden_line, "
                  "fast_renderworks, final_renderworks";
        return false;
    }

    MCObjectHandle hLayer = gSDK->GetActiveLayer();
    if (!hLayer) {
        err_msg = "No active layer available";
        return false;
    }
    gSDK->SetRenderMode(hLayer, it->second, true, false);
    return true;
}

CommandResult CmdHostInfo() {
    short host_id = 0;
    Byte version = 0, major_rev = 0, minor_rev = 0;
    TXString product_name, product_version;
    gSDK->GetHostInfo(host_id, version, major_rev, minor_rev, product_name, product_version);

    std::string doc_name, doc_path;
    bool doc_saved = false;
    VectorWorks::Filing::IFileIdentifierPtr doc_file;
    if (gSDK->GetActiveDocument(&doc_file, doc_saved) && doc_file != nullptr) {
        TXString tx_name, tx_path;
        doc_file->GetFileName(tx_name);
        doc_file->GetFileFullPath(tx_path);
        doc_name = tx_name.GetStdString();
        doc_path = tx_path.GetStdString();
    }

    UnitsType units{};
    gSDK->GetUnits(units);

    nlohmann::json res = {
        {"host_id", static_cast<int>(host_id)},
        {"version", static_cast<int>(version)},
        {"major_rev", static_cast<int>(major_rev)},
        {"minor_rev", static_cast<int>(minor_rev)},
        {"product_name", product_name.GetStdString()},
        {"product_version", product_version.GetStdString()},
        {"doc_name", doc_name},
        {"doc_path", doc_path},
        {"doc_saved", doc_saved},
        {"units", {
            {"format", static_cast<int>(units.format)},
            {"units_per_inch", static_cast<double>(units.unitsPerInch)},
            {"unit_mark", units.unitMark.GetStdString()},
            {"display_accuracy", static_cast<int>(units.displayAccuracy)},
        }},
    };
    return CommandResult::Success(std::move(res));
}

CommandResult CmdSetView(const nlohmann::json& params) {
    if (!params.contains("view") || !params["view"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'view'");
    }
    const std::string view = params["view"].get<std::string>();
    bool fit = false, redraw = true;
    std::string err;
    if (!OptBool(params, "fit_to_objects", false, fit, err) ||
        !OptBool(params, "redraw", true, redraw, err)) {
        return CommandResult::Error("invalid_params", err);
    }

    if (!ApplyView(view, err)) {
        return CommandResult::Error("invalid_params", err);
    }
    if (fit) {
        gSDK->DoMenuName(TXString("Fit To Objects"), 0);
    }
    if (redraw) {
        gSDK->DrawScreen(ViewRect(), true);
    }
    return CommandResult::Success({{"view", view}, {"applied", true}});
}

CommandResult CmdSetRenderMode(const nlohmann::json& params) {
    if (!params.contains("mode") || !params["mode"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'mode'");
    }
    const std::string mode = params["mode"].get<std::string>();
    bool redraw = true;
    std::string err;
    if (!OptBool(params, "redraw", true, redraw, err)) {
        return CommandResult::Error("invalid_params", err);
    }

    if (!ApplyRenderMode(mode, err)) {
        return CommandResult::Error("invalid_params", err);
    }
    if (redraw) {
        gSDK->DrawScreen(ViewRect(), true);
    }
    return CommandResult::Success({{"mode", mode}, {"applied", true}});
}

CommandResult CmdListSavedViews() {
    nlohmann::json views = nlohmann::json::array();
    const short count = gSDK->GetNumSavedViews();
    for (short i = 1; i <= count; ++i) {
        TXString name;
        if (gSDK->GetSavedView(i, name)) {
            views.push_back(name.GetStdString());
        }
    }
    return CommandResult::Success({{"views", std::move(views)}});
}

CommandResult CmdRestoreSavedView(const nlohmann::json& params) {
    if (!params.contains("name") || !params["name"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'name'");
    }
    const std::string name = params["name"].get<std::string>();
    bool redraw = true;
    std::string err;
    if (!OptBool(params, "redraw", true, redraw, err)) {
        return CommandResult::Error("invalid_params", err);
    }

    bool found = false;
    const short count = gSDK->GetNumSavedViews();
    for (short i = 1; i <= count; ++i) {
        TXString sv;
        if (gSDK->GetSavedView(i, sv) && sv.GetStdString() == name) {
            found = true;
            break;
        }
    }
    if (!found) {
        return CommandResult::Error("invalid_params", "Saved view not found: " + name);
    }

    gSDK->RestoreSavedView(TXString(name));
    if (redraw) {
        gSDK->DrawScreen(ViewRect(), true);
    }
    return CommandResult::Success({{"name", name}, {"restored", true}});
}

CommandResult CmdCaptureViewport(const nlohmann::json& params) {
    bool update_viewports = false, return_base64 = true, fit_to_objects = false;
    std::string view_opt, render_mode_opt, path_opt, err;
    if (!OptBool(params, "update_viewports", false, update_viewports, err) ||
        !OptBool(params, "return_base64", true, return_base64, err) ||
        !OptBool(params, "fit_to_objects", false, fit_to_objects, err) ||
        !OptString(params, "view", "", view_opt, err) ||
        !OptString(params, "render_mode", "", render_mode_opt, err) ||
        !OptString(params, "path", "", path_opt, err)) {
        return CommandResult::Error("invalid_params", err);
    }

    if (!view_opt.empty()) {
        if (!ApplyView(view_opt, err)) {
            return CommandResult::Error("invalid_params", err);
        }
    }
    if (!render_mode_opt.empty()) {
        if (!ApplyRenderMode(render_mode_opt, err)) {
            return CommandResult::Error("invalid_params", err);
        }
    }
    if (fit_to_objects) {
        gSDK->DoMenuName(TXString("Fit To Objects"), 0);
    }

    gSDK->DrawScreen(ViewRect(), true);

    std::string out_path;
    bool is_temp = false;
    if (!path_opt.empty()) {
        out_path = path_opt;
    } else {
        const uint64_t seq = ++gTempCounter;
        out_path = "/tmp/vw_mcp_cap_" + std::to_string(::getpid()) + "_" + std::to_string(seq) + ".png";
        is_temp = true;
    }

    VectorWorks::Filing::IFileIdentifierPtr file_id(VectorWorks::Filing::IID_FileIdentifier);
    if (!file_id) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_FileIdentifier");
    }
    if (VCOM_FAILED(file_id->Set(TXString(out_path)))) {
        return CommandResult::Error("invalid_params", "Invalid export path: " + out_path);
    }

    VectorWorks::SExportImageOptions opts;
    opts.fExportRect           = ViewRect(); // empty => full drawing pane
    opts.fUpdateVewports       = update_viewports;
    opts.fResetAllPlugIns      = false;
    opts.fExportGeoreferencing = false;

    const bool exported = gSDK->ExportImage(file_id, opts);
    if (!exported) {
        if (is_temp) ::unlink(out_path.c_str());
        return CommandResult::Error("sdk_error", "gSDK->ExportImage failed for path: " + out_path);
    }

    std::string bytes;
    if (!ReadFileAll(out_path, bytes)) {
        if (is_temp) ::unlink(out_path.c_str());
        return CommandResult::Error("sdk_error", "Exported image file could not be read: " + out_path);
    }

    if (bytes.empty()) {
        if (is_temp) ::unlink(out_path.c_str());
        return CommandResult::Error("sdk_error", "Exported image file was empty");
    }

    const std::string lower_path = ToLowerAscii(out_path);
    const bool wants_jpeg =
        (lower_path.size() >= 4 && lower_path.compare(lower_path.size() - 4, 4, ".jpg") == 0) ||
        (lower_path.size() >= 5 && lower_path.compare(lower_path.size() - 5, 5, ".jpeg") == 0);

    // gSDK->ExportImage often emits JPEG/TIFF based on VW's saved export preferences
    // even when out_path ends in .png. Transcode to real PNG via AppKit when PNG is wanted.
    if (!wants_jpeg && !HasPngMagic(bytes)) {
        std::string png_bytes;
        if (ConvertImageBytesToPng(bytes, png_bytes)) {
            bytes = std::move(png_bytes);
            if (!is_temp) {
                (void)WriteFileAll(out_path, bytes);
            }
        }
    }

    if (is_temp) {
        ::unlink(out_path.c_str());
    }

    std::string mime_type = "application/octet-stream";
    if (HasPngMagic(bytes)) {
        mime_type = "image/png";
    } else if (HasJpegMagic(bytes)) {
        mime_type = "image/jpeg";
    } else {
        mime_type = wants_jpeg ? "image/jpeg" : "image/png";
    }

    nlohmann::json res = {
        {"mime_type", mime_type},
        {"size_bytes", static_cast<int64_t>(bytes.size())},
    };
    if (!is_temp) {
        res["path"] = out_path;
    }
    if (return_base64) {
        res["base64"] = Base64Encode(bytes);
    }
    return CommandResult::Success(std::move(res));
}

std::string GetHomeDir() {
    const char* home = std::getenv("HOME");
    if (home && home[0]) {
        return std::string(home);
    }
    if (struct passwd* pw = ::getpwuid(::getuid()); pw && pw->pw_dir && pw->pw_dir[0]) {
        return std::string(pw->pw_dir);
    }
    return "";
}

std::string ExpandHomePath(std::string p) {
    p = Trim(p);
    if (p.empty()) return p;

    const std::string home = GetHomeDir();
    if (home.empty()) return p;

    if (p == "~") {
        return home;
    }
    if (p.size() >= 2 && p[0] == '~' && p[1] == '/') {
        return home + p.substr(1);
    }
    if (p == "$HOME" || p == "${HOME}") {
        return home;
    }
    if (p.rfind("$HOME/", 0) == 0) {
        return home + p.substr(5);
    }
    if (p.rfind("${HOME}/", 0) == 0) {
        return home + p.substr(7);
    }
    return p;
}

struct ActiveLayerGuard {
    MCObjectHandle orig_layer{nullptr};
    bool switched{false};
    ActiveLayerGuard() {
        if (gSDK != nullptr) {
            orig_layer = gSDK->GetActiveLayer();
        }
    }
    void SwitchTo(MCObjectHandle target) {
        if (gSDK != nullptr && target != nullptr && target != gSDK->GetActiveLayer()) {
            gSDK->SetCurrentLayer(target);
            switched = true;
        }
    }
    ~ActiveLayerGuard() {
        if (switched && gSDK != nullptr && orig_layer != nullptr &&
            orig_layer != gSDK->GetActiveLayer()) {
            gSDK->SetCurrentLayer(orig_layer);
        }
    }
};

CommandResult CmdExportPdf(const nlohmann::json& params) {
    if (!params.contains("path") || !params["path"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'path'");
    }
    const std::string out_path = ExpandHomePath(params["path"].get<std::string>());
    if (out_path.empty()) {
        return CommandResult::Error("invalid_params", "Parameter 'path' must not be empty");
    }

    std::string layer_name, saved_view, param_err;
    int resolution = 300;
    bool update_viewports = false;
    bool open_in_viewer = false;
    if (!OptString(params, "layer", "", layer_name, param_err) ||
        !OptString(params, "saved_view", "", saved_view, param_err) ||
        !OptInt(params, "resolution", 300, resolution, param_err) ||
        !OptBool(params, "update_viewports", false, update_viewports, param_err) ||
        !OptBool(params, "open_in_viewer", false, open_in_viewer, param_err)) {
        return CommandResult::Error("invalid_params", param_err);
    }
    resolution = std::clamp(resolution, 72, 1200);

    std::vector<std::string> saved_views;
    if (params.contains("saved_views") && !params["saved_views"].is_null()) {
        if (!params["saved_views"].is_array()) {
            return CommandResult::Error("invalid_params", "Parameter 'saved_views' must be an array of strings");
        }
        for (const auto& item : params["saved_views"]) {
            if (!item.is_string()) {
                return CommandResult::Error("invalid_params", "Parameter 'saved_views' must contain only strings");
            }
            const std::string sv = item.get<std::string>();
            if (!sv.empty()) saved_views.push_back(sv);
        }
    }

    std::vector<std::string> layers;
    if (params.contains("layers") && !params["layers"].is_null()) {
        if (!params["layers"].is_array()) {
            return CommandResult::Error("invalid_params", "Parameter 'layers' must be an array of strings");
        }
        for (const auto& item : params["layers"]) {
            if (!item.is_string()) {
                return CommandResult::Error("invalid_params", "Parameter 'layers' must contain only strings");
            }
            const std::string ln = item.get<std::string>();
            if (!ln.empty()) layers.push_back(ln);
        }
    }

    // Validate all requested layer handles upfront before opening the PDF file.
    MCObjectHandle single_layer_h = nullptr;
    if (!layer_name.empty()) {
        single_layer_h = gSDK->GetNamedLayer(TXString(layer_name));
        if (!single_layer_h) {
            return CommandResult::Error("invalid_params", "Layer not found: " + layer_name);
        }
    }
    std::vector<std::pair<std::string, MCObjectHandle>> layer_handles;
    for (const auto& ln : layers) {
        MCObjectHandle lh = gSDK->GetNamedLayer(TXString(ln));
        if (!lh) {
            return CommandResult::Error("invalid_params", "Layer not found: " + ln);
        }
        layer_handles.emplace_back(ln, lh);
    }

    // Ensure parent directory exists.
    std::filesystem::path fs_path(out_path);
    std::filesystem::path parent = fs_path.parent_path();
    if (!parent.empty()) {
        std::error_code ec;
        std::filesystem::create_directories(parent, ec);
        if (ec) {
            return CommandResult::Error(
                "sdk_error",
                "Failed to create output directory '" + parent.string() + "': " + ec.message());
        }
    }

    // Remove any stale file at out_path so verification checks fresh output only.
    {
        std::error_code rm_ec;
        std::filesystem::remove(fs_path, rm_ec);
    }

    VectorWorks::Filing::IExportPDFPtr pdf(VectorWorks::Filing::IID_ExportPDF);
    if (!pdf) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_ExportPDF");
    }

    VectorWorks::Filing::IFileIdentifierPtr file_id(VectorWorks::Filing::IID_FileIdentifier);
    if (!file_id) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_FileIdentifier");
    }
    if (VCOM_FAILED(file_id->Set(TXString(out_path)))) {
        return CommandResult::Error("invalid_params", "Invalid PDF export path: " + out_path);
    }

    VectorWorks::Filing::SExportPDFOptions opts;
    (void)pdf->GetOptions(opts);
    opts.fSizeOf                = sizeof(VectorWorks::Filing::SExportPDFOptions);
    opts.fStandardFormat        = VectorWorks::Filing::SExportPDFOptions::ePDF;
    opts.fResolution            = static_cast<Sint32>(resolution);
    opts.fOpenInViewer          = open_in_viewer;
    opts.fUpdateViewports       = update_viewports;
    opts.fResetPluginObjects    = false;
    opts.fRecalculateWorksheets = false;
    opts.fExportRangeKind       = VectorWorks::Filing::SExportPDFOptions::eAllPages;

    VCOMError opt_err = pdf->SetOptions(opts);
    if (VCOM_FAILED(opt_err)) {
        return CommandResult::Error(
            "sdk_error",
            "IExportPDF::SetOptions failed with VCOMError " + std::to_string(opt_err));
    }

    ActiveLayerGuard layer_guard;

    VCOMError open_err = pdf->OpenPDFDocument(file_id);
    if (VCOM_FAILED(open_err)) {
        return CommandResult::Error(
            "sdk_error",
            "IExportPDF::OpenPDFDocument failed with VCOMError " + std::to_string(open_err));
    }

    struct ClosePdfGuard {
        VectorWorks::Filing::IExportPDF* pdf{nullptr};
        bool open{false};
        VCOMError Close() {
            if (!open || !pdf) return kVCOMError_NoError;
            open = false;
            return pdf->ClosePDFDocument();
        }
        ~ClosePdfGuard() { (void)Close(); }
    } close_guard{pdf, true};

    nlohmann::json pages = nlohmann::json::array();

    if (!saved_views.empty()) {
        for (const auto& sv : saved_views) {
            VCOMError exp_err = pdf->ExportPDFPages(TXString(sv));
            if (VCOM_FAILED(exp_err)) {
                return CommandResult::Error(
                    "sdk_error",
                    "IExportPDF::ExportPDFPages('" + sv + "') failed with VCOMError " +
                        std::to_string(exp_err));
            }
            pages.push_back(sv);
        }
    } else if (!saved_view.empty()) {
        VCOMError exp_err = pdf->ExportPDFPages(TXString(saved_view));
        if (VCOM_FAILED(exp_err)) {
            return CommandResult::Error(
                "sdk_error",
                "IExportPDF::ExportPDFPages('" + saved_view + "') failed with VCOMError " +
                    std::to_string(exp_err));
        }
        pages.push_back(saved_view);
    } else if (!layer_handles.empty()) {
        for (const auto& kv : layer_handles) {
            layer_guard.SwitchTo(kv.second);
            gSDK->DrawScreen(ViewRect(), true);
            VCOMError exp_err = pdf->ExportPDFPages(TXString(""));
            if (VCOM_FAILED(exp_err)) {
                return CommandResult::Error(
                    "sdk_error",
                    "IExportPDF::ExportPDFPages on layer '" + kv.first +
                        "' failed with VCOMError " + std::to_string(exp_err));
            }
            pages.push_back(kv.first);
        }
    } else {
        std::string page_label = layer_name;
        if (single_layer_h != nullptr) {
            layer_guard.SwitchTo(single_layer_h);
        } else if (MCObjectHandle active_h = gSDK->GetActiveLayer()) {
            TXString tx_name;
            gSDK->GetObjectName(active_h, tx_name);
            page_label = tx_name.GetStdString();
        }
        gSDK->DrawScreen(ViewRect(), true);
        VCOMError exp_err = pdf->ExportPDFPages(TXString(""));
        if (VCOM_FAILED(exp_err)) {
            return CommandResult::Error(
                "sdk_error",
                "IExportPDF::ExportPDFPages failed with VCOMError " + std::to_string(exp_err));
        }
        pages.push_back(page_label);
    }

    VCOMError close_err = close_guard.Close();
    if (VCOM_FAILED(close_err)) {
        return CommandResult::Error(
            "sdk_error",
            "IExportPDF::ClosePDFDocument failed with VCOMError " + std::to_string(close_err));
    }

    // Verify file exists on disk, is non-empty, and begins with %PDF- magic bytes.
    std::error_code st_ec;
    if (!std::filesystem::exists(fs_path, st_ec) || st_ec) {
        return CommandResult::Error(
            "sdk_error",
            "PDF export completed without creating file: " + out_path);
    }
    const auto size_bytes = std::filesystem::file_size(fs_path, st_ec);
    if (st_ec || size_bytes < 5) {
        return CommandResult::Error(
            "sdk_error",
            "Exported PDF file is empty or too small (" + std::to_string(size_bytes) +
                " bytes): " + out_path);
    }
    std::ifstream ifs(out_path, std::ios::binary);
    char magic[5]{};
    ifs.read(magic, 5);
    if (ifs.gcount() < 5 || std::string(magic, 5) != "%PDF-") {
        return CommandResult::Error(
            "sdk_error",
            "Exported file does not have a valid %PDF- header: " + out_path);
    }

    return CommandResult::Success({
        {"path", out_path},
        {"exists", true},
        {"size_bytes", static_cast<int64_t>(size_bytes)},
        {"pages", std::move(pages)},
    });
}

// ---- CAD / BIM export (v3.8.0) ----
// Resolves 'path', checks its extension, creates the parent folder and removes a stale file, so
// the check after the export only sees fresh output.
static bool PrepareExportPath(const nlohmann::json& params, const std::vector<std::string>& exts,
                              std::string& out_path, std::string& ext, std::string& err) {
    if (!params.contains("path") || !params["path"].is_string()) {
        err = "Missing required string parameter 'path'";
        return false;
    }
    out_path = ExpandHomePath(params["path"].get<std::string>());
    std::filesystem::path fp(out_path);
    if (out_path.empty() || !fp.is_absolute() || fp.filename().empty()) {
        err = "Parameter 'path' must be an absolute file path (~ is allowed)";
        return false;
    }
    ext = ToLowerAscii(fp.extension().string());
    if (std::find(exts.begin(), exts.end(), ext) == exts.end()) {
        std::string list;
        for (const auto& e : exts) list += (list.empty() ? "" : ", ") + e;
        err = "The file name must end in " + list + " (got '" + fp.filename().string() + "')";
        return false;
    }
    std::error_code ec;
    std::filesystem::create_directories(fp.parent_path(), ec);
    if (ec) {
        err = "Could not create the folder '" + fp.parent_path().string() + "': " + ec.message();
        return false;
    }
    std::filesystem::remove(fp, ec);
    return true;
}

static int64_t ExportedSize(const std::string& path) {
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec)) return -1;
    const auto n = std::filesystem::file_size(path, ec);
    return ec ? -1 : static_cast<int64_t>(n);
}

static std::string ReadHead(const std::string& path, size_t n) {
    std::ifstream ifs(path, std::ios::binary);
    std::string buf(n, '\0');
    ifs.read(&buf[0], static_cast<std::streamsize>(n));
    buf.resize(static_cast<size_t>(std::max<std::streamsize>(0, ifs.gcount())));
    return buf;
}

// Some exporters finish their work (progress window, undo event) on the next event Vectorworks
// handles. Post a harmless application event so that happens without the user touching the app.
static void WakeEventLoop() {
    NSEvent* ev = [NSEvent otherEventWithType:NSEventTypeApplicationDefined
                                     location:NSZeroPoint
                                modifierFlags:0
                                    timestamp:0
                                 windowNumber:0
                                      context:nil
                                      subtype:0
                                        data1:0
                                        data2:0];
    if (ev != nil) [NSApp postEvent:ev atStart:NO];
}

static std::string LayerName(MCObjectHandle h) {
    if (h == nullptr) return "";
    TXString n;
    gSDK->GetObjectName(h, n);
    return n.GetStdString();
}

CommandResult CmdExportDwg(const nlohmann::json& params) {
    using namespace VectorWorks::Filing;
    std::string out_path, ext, err, version, layer_name;
    bool selected_only = false;
    if (!PrepareExportPath(params, {".dwg", ".dxf"}, out_path, ext, err) ||
        !OptString(params, "version", "2018", version, err) ||
        !OptString(params, "layer", "", layer_name, err) ||
        !OptBool(params, "selected_only", false, selected_only, err)) {
        return CommandResult::Error("invalid_params", err);
    }
    static const std::vector<std::pair<std::string, EDXFExportVersion>> kVersions = {
        {"2018", EDXFExportVersion::kEV_2018}, {"2013", EDXFExportVersion::kEV_2013},
        {"2010", EDXFExportVersion::kEV_2010}, {"2007", EDXFExportVersion::kEV_2007},
        {"2004", EDXFExportVersion::kEV_2004}, {"2000", EDXFExportVersion::kEV_2000},
        {"r14", EDXFExportVersion::kEV_14},    {"r12", EDXFExportVersion::kEV_12}};
    const std::string vkey = ToLowerAscii(version);
    auto vit = std::find_if(kVersions.begin(), kVersions.end(),
                            [&](const auto& kv) { return kv.first == vkey; });
    if (vit == kVersions.end()) {
        return CommandResult::Error("invalid_params",
                                    "Unknown version '" + version + "'; use 2018, 2013, 2010, 2007, 2004, 2000, R14 or R12");
    }

    ActiveLayerGuard layer_guard;
    if (!layer_name.empty()) {
        MCObjectHandle lh = gSDK->GetNamedLayer(TXString(layer_name));
        if (lh == nullptr) return CommandResult::Error("invalid_params", "Layer not found: " + layer_name);
        layer_guard.SwitchTo(lh);
    }

    IImportExportDWGPtr dwg(IID_IImportExportDWG);
    if (!dwg) return CommandResult::Error("sdk_error", "Failed to acquire the DWG/DXF exporter");
    SExportOptionsForPublish opts{};
    VCOMError init_err = dwg->InitExportOptions(EExportMode::eDWGDXF, &opts);
    if (VCOM_FAILED(init_err)) {
        return CommandResult::Error("sdk_error", "Could not read the DWG export settings (VCOMError " +
                                                     std::to_string(init_err) + ")");
    }
    opts.fWritingMode = EExportMode::eDWGDXF;
    opts.fFileType = (ext == ".dxf") ? EDXFExportFileType::eDXF : EDXFExportFileType::eDWG;
    opts.fVersion = vit->second;
    opts.fExportSelectedObjects = selected_only;
    if (params.contains("classes_as_layers") && params["classes_as_layers"].is_boolean())
        opts.fExpClassesAsLayers = params["classes_as_layers"].get<bool>();
    opts.fCreateSeparateFolder = false;
    opts.fFilesInSubFolder = false;
    opts.fCreateFilesForLayers = false;

    std::filesystem::path fp(out_path);
    IFolderIdentifierPtr folder(IID_FolderIdentifier);
    if (!folder || VCOM_FAILED(folder->Set(TXString(fp.parent_path().string())))) {
        return CommandResult::Error("invalid_params", "Invalid export folder: " + fp.parent_path().string());
    }
    IFolderIdentifier* folder_raw = folder;
    const std::string active = LayerName(gSDK->GetActiveLayer());
    VCOMError exp_err = dwg->Export(static_cast<short>(EExportMode::eDWGDXF), &folder_raw,
                                    TXString(fp.stem().string()), &opts, /*isSilentExport=*/true);
    bool aborted = false;
    dwg->IsImportExportAborted(aborted);
    if (gSDK->IsCurrentlyBuildingAnUndoEvent()) gSDK->EndUndoEvent();
    if (VCOM_FAILED(exp_err) || aborted) {
        return CommandResult::Error("sdk_error", std::string("The DWG/DXF export ") +
                                                     (aborted ? "was cancelled" : "failed (VCOMError " + std::to_string(exp_err) + ")"));
    }
    const int64_t size = ExportedSize(out_path);
    const std::string head = ReadHead(out_path, 64);
    const bool looks_ok = ext == ".dwg" ? head.rfind("AC10", 0) == 0 : head.find("SECTION") != std::string::npos;
    if (size <= 0 || !looks_ok) {
        return CommandResult::Error("sdk_error", "Vectorworks reported success but no valid " + ext.substr(1) +
                                                     " file was written at " + out_path);
    }
    return CommandResult::Success({{"path", out_path},
                                   {"format", ext.substr(1)},
                                   {"version", vit->first == "r14" ? "R14" : vit->first == "r12" ? "R12" : vit->first},
                                   {"size_bytes", size},
                                   {"layer", active},
                                   {"selected_only", selected_only},
                                   {"classes_as_layers", opts.fExpClassesAsLayers}});
}

CommandResult CmdExportIfc(const nlohmann::json& params) {
    std::string out_path, ext, err;
    if (!PrepareExportPath(params, {".ifc"}, out_path, ext, err)) {
        return CommandResult::Error("invalid_params", err);
    }
    VCOMPtr<VectorWorks::IFCLib::IIFCSupport> ifc(VectorWorks::IFCLib::IID_IFCSupport);
    if (!ifc) return CommandResult::Error("sdk_error", "Failed to acquire the IFC exporter");
    VectorWorks::Filing::IFileIdentifierPtr fid(VectorWorks::Filing::IID_FileIdentifier);
    if (!fid || VCOM_FAILED(fid->Set(TXString(out_path)))) {
        return CommandResult::Error("invalid_params", "Invalid IFC export path: " + out_path);
    }
    VCOMError exp_err = ifc->IFC_ExportNoUI(fid);
    // The IFC exporter leaves its own undo event open (and its progress window up) until the next
    // event Vectorworks handles; close the event and wake the event loop so the app is idle again.
    bool closed_undo = false;
    if (gSDK->IsCurrentlyBuildingAnUndoEvent()) {
        gSDK->EndUndoEvent();
        closed_undo = true;
    }
    WakeEventLoop();
    const int64_t size = ExportedSize(out_path);
    if (VCOM_FAILED(exp_err) || size <= 0) {
        return CommandResult::Error(
            "needs_setup",
            "Vectorworks did not write the IFC file. Vectorworks only exports IFC without a dialog once "
            "the drawing has IFC export settings: run File > Export > Export IFC Project... once in this "
            "drawing (any file name), then try again.");
    }
    const std::string head = ReadHead(out_path, 4096);
    if (head.rfind("ISO-10303-21", 0) != 0) {
        return CommandResult::Error("sdk_error", "The exported file is not an IFC file: " + out_path);
    }
    std::string schema;
    const auto pos = head.find("FILE_SCHEMA(('");
    if (pos != std::string::npos) {
        const auto start = pos + 14;
        const auto end = head.find('\'', start);
        if (end != std::string::npos) schema = head.substr(start, end - start);
    }
    return CommandResult::Success({{"path", out_path},
                                   {"format", "ifc"},
                                   {"schema", schema},
                                   {"size_bytes", size},
                                   {"closed_open_undo", closed_undo}});
}
// ---- end CAD / BIM export ----


CommandResult CmdDoMenu(const nlohmann::json& params) {
    if (!params.contains("name") || !params["name"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'name'");
    }
    const std::string name = params["name"].get<std::string>();
    int chunk_index = 0;
    std::string err;
    if (!OptInt(params, "chunk_index", 0, chunk_index, err)) {
        return CommandResult::Error("invalid_params", err);
    }
    const short rc = gSDK->DoMenuName(TXString(name), static_cast<short>(chunk_index));
    return CommandResult::Success({
        {"name", name},
        {"chunk_index", chunk_index},
        {"return_code", static_cast<int>(rc)},
    });
}

CommandResult CmdSetTool(const nlohmann::json& params) {
    if (!params.contains("name") || !params["name"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'name'");
    }
    const std::string name = params["name"].get<std::string>();
    const Boolean ok = gSDK->SetToolByName(TXString(name));
    return CommandResult::Success({
        {"name", name},
        {"activated", static_cast<bool>(ok)},
    });
}

CommandResult CmdExecutePython(const nlohmann::json& params) {
    if (!params.contains("code") || !params["code"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'code'");
    }

    const std::string code = params["code"].get<std::string>();
    bool wrap_undo = true;
    std::string undo_name, param_err;
    if (!OptBool(params, "wrap_undo", true, wrap_undo, param_err) ||
        !OptString(params, "undo_name", "AI Python Script", undo_name, param_err)) {
        return CommandResult::Error("invalid_params", param_err);
    }
    if (undo_name.empty()) undo_name = "AI Python Script";

    nlohmann::json extra_paths = nlohmann::json::array();
    if (params.contains("extra_paths") && !params["extra_paths"].is_null()) {
        if (!params["extra_paths"].is_array()) {
            return CommandResult::Error("invalid_params", "Parameter 'extra_paths' must be an array");
        }
        extra_paths = params["extra_paths"];
    }
    nlohmann::json inject_vars = nlohmann::json::object();
    if (params.contains("inject_vars") && !params["inject_vars"].is_null()) {
        if (!params["inject_vars"].is_object()) {
            return CommandResult::Error("invalid_params", "Parameter 'inject_vars' must be an object");
        }
        inject_vars = params["inject_vars"];
    }

    VectorWorks::Scripting::IPythonScriptEnginePtr py(
        VectorWorks::Scripting::IID_PythonScriptEngine);
    if (!py) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_PythonScriptEngine");
    }

    const nlohmann::json req_payload = {
        {"code", code},
        {"extra_paths", extra_paths},
        {"inject_vars", inject_vars},
    };

    ScopedTempFile req_file, res_file;
    if (!req_file.Create("/tmp/vw_mcp_pyreq_") || !res_file.Create("/tmp/vw_mcp_pyres_")) {
        return CommandResult::Error("internal", "Failed to create temporary IPC files for execute_python");
    }
    if (!WriteFileAll(req_file.path, SafeDump(req_payload))) {
        return CommandResult::Error("internal", "Failed to write execute_python request temp file");
    }

    // Pass only tiny file paths (<256 bytes) through VW's 32 KiB-capped Repository.
    const nlohmann::json boot_json = {
        {"req_path", req_file.path},
        {"res_path", res_file.path},
    };
    RepoKeyCleanup cleanup{py, {"vw_mcp_boot"}};
    py->Repository_SetValue(TXString("vw_mcp_boot"), VWVariant(TXString(SafeDump(boot_json))));

    static const char* kHarness = R"PY(
import sys, io, json, traceback
import vs

_boot_raw = vs.Rpstr_GetValueStr("vw_mcp_boot", "{}")
_boot = json.loads(_boot_raw) if _boot_raw else {}
_req_path = _boot.get("req_path", "")
_res_path = _boot.get("res_path", "")

_out_buf = io.StringIO()
_err_buf = io.StringIO()
_orig_out, _orig_err = sys.stdout, sys.stderr
sys.stdout, sys.stderr = _out_buf, _err_buf

_resp = None
try:
    with open(_req_path, "r", encoding="utf-8") as _rf:
        _req = json.loads(_rf.read())
    for _p in _req.get("extra_paths") or []:
        if isinstance(_p, str) and _p and _p not in sys.path:
            sys.path.insert(0, _p)
    _ns = {"__name__": "__main__", "vs": vs}
    _inject = _req.get("inject_vars") or {}
    if isinstance(_inject, dict):
        _ns.update(_inject)
    _code_obj = compile(_req.get("code", ""), "<mcp_python>", "exec")
    exec(_code_obj, _ns, _ns)
    _val = _ns.get("result", None)
    try:
        _val_json = json.loads(json.dumps(_val, ensure_ascii=False, default=str))
    except Exception:
        _val_json = str(_val)
    _resp = {
        "ok": True,
        "result": _val_json,
        "stdout": _out_buf.getvalue(),
        "stderr": _err_buf.getvalue(),
    }
except Exception as _exc:
    _resp = {
        "ok": False,
        "error": {
            "code": "python_error",
            "message": str(_exc),
            "traceback": traceback.format_exc(),
        },
        "stdout": _out_buf.getvalue(),
        "stderr": _err_buf.getvalue(),
    }
finally:
    sys.stdout, sys.stderr = _orig_out, _orig_err
    if _resp is not None and _res_path:
        with open(_res_path, "w", encoding="utf-8") as _wf:
            _wf.write(json.dumps(_resp, ensure_ascii=False, default=str))
)PY";

    VectorWorks::Scripting::CDefaultPythonLogger logger;
    VCOMError err = kVCOMError_NoError;
    {
        SuppressVSErrorsGuard suppress_guard;
        UndoEventGuard undo_guard(wrap_undo, undo_name);
        // MUST use ScriptContext_Begin + ScriptContext_RunEx (NOT ExecuteScript):
        // ExecuteScript does not push Vectorworks's internal VS execution context,
        // causing vs.Layer() and other VS runtime calls to SIGSEGV on NULL context.
        err = py->ScriptContext_Begin(TXString(kHarness), &logger, nullptr);
        if (VCOM_SUCCEEDED(err)) {
            err = py->ScriptContext_RunEx(&logger);
        }
    }

    const std::string logger_out = logger.fOutput.GetStdString();
    const std::string logger_err = logger.fErrors.GetStdString();

    std::string res_raw;
    if (!ReadFileAll(res_file.path, res_raw) || res_raw.empty()) {
        return CommandResult::Error(
            "python_error",
            VCOM_FAILED(err)
                ? ("IPythonScriptEngine::ScriptContext_RunEx failed with VCOMError " + std::to_string(err))
                : "Python execution produced no response payload",
            logger_err,
            logger_out,
            logger_err);
    }
    nlohmann::json parsed;
    try {
        parsed = nlohmann::json::parse(res_raw);
    } catch (const std::exception& ex) {
        return CommandResult::Error(
            "internal",
            std::string("Failed to parse Python harness response: ") + ex.what(),
            res_raw,
            logger_out,
            logger_err);
    }

    std::string parsed_out, parsed_err, unused_err;
    (void)OptString(parsed, "stdout", "", parsed_out, unused_err);
    (void)OptString(parsed, "stderr", "", parsed_err, unused_err);
    const std::string merged_out = MergeOutput(parsed_out, logger_out);
    const std::string merged_err = MergeOutput(parsed_err, logger_err);

    bool py_ok = false;
    (void)OptBool(parsed, "ok", false, py_ok, unused_err);
    if (py_ok) {
        nlohmann::json val = parsed.contains("result") ? parsed["result"] : nlohmann::json(nullptr);
        return CommandResult::Success(
            {
                {"result", val},
                {"stdout", merged_out},
                {"stderr", merged_err},
            },
            merged_out,
            merged_err);
    }

    std::string ecode = "python_error";
    std::string emsg  = "Python execution failed";
    std::string etb;
    if (parsed.contains("error") && parsed["error"].is_object()) {
        (void)OptString(parsed["error"], "code", ecode, ecode, unused_err);
        (void)OptString(parsed["error"], "message", emsg, emsg, unused_err);
        (void)OptString(parsed["error"], "traceback", "", etb, unused_err);
    }
    return CommandResult::Error(ecode, emsg, etb, merged_out, merged_err);
}

CommandResult CmdExecuteVectorScript(const nlohmann::json& params) {
    if (!params.contains("code") || !params["code"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'code'");
    }
    const std::string code = params["code"].get<std::string>();
    bool wrap_undo = true;
    std::string undo_name, param_err;
    if (!OptBool(params, "wrap_undo", true, wrap_undo, param_err) ||
        !OptString(params, "undo_name", "AI VectorScript", undo_name, param_err)) {
        return CommandResult::Error("invalid_params", param_err);
    }
    if (undo_name.empty()) undo_name = "AI VectorScript";

    VectorWorks::Scripting::IVectorScriptEnginePtr vs_eng(
        VectorWorks::Scripting::IID_VectorScriptEngine);
    if (!vs_eng) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_VectorScriptEngine");
    }

    SuppressVSErrorsGuard suppress_guard;

    // NOTE: Do NOT call vs_eng->CompileScript() before ExecuteScript(): in VW 2026
    // CompileScript invokes a modal dialog (-[NSApplication runModalForWindow:])
    // even when inShouldDisplayDialogs == false. ExecuteScript compiles & runs
    // directly under SuppressVSErrorsGuard (program var 9876).
    VCOMError exec_err = kVCOMError_NoError;
    {
        UndoEventGuard undo_guard(wrap_undo, undo_name);
        exec_err = vs_eng->ExecuteScript(TXString(code));
    }
    if (VCOM_FAILED(exec_err)) {
        return CommandResult::Error(
            "vs_error",
            "IVectorScriptEngine::ExecuteScript failed with VCOMError " +
                std::to_string(exec_err));
    }

    return CommandResult::Success({{"executed", true}});
}

CommandResult CmdRunCommand(const nlohmann::json& params, const std::string& bundle_runtime_dir) {
    if (!params.contains("command") || !params["command"].is_string()) {
        return CommandResult::Error("invalid_params", "Missing required string parameter 'command'");
    }
    const std::string command = params["command"].get<std::string>();
    nlohmann::json args = nlohmann::json::object();
    if (params.contains("args") && !params["args"].is_null()) {
        if (!params["args"].is_object()) {
            return CommandResult::Error("invalid_params", "'args' must be a JSON object");
        }
        args = params["args"];
    }
    bool wrap_undo = true, do_reload = false;
    std::string undo_name, param_err;
    if (!OptBool(params, "wrap_undo", true, wrap_undo, param_err) ||
        !OptString(params, "undo_name", std::string("AI: ") + command, undo_name, param_err) ||
        !OptBool(params, "reload", false, do_reload, param_err)) {
        return CommandResult::Error("invalid_params", param_err);
    }
    if (undo_name.empty()) undo_name = std::string("AI: ") + command;

    const std::string runtime_dir = ResolveRuntimeDir(params, bundle_runtime_dir);
    const std::string parent_dir  = ParentDir(runtime_dir);

    VectorWorks::Scripting::IPythonScriptEnginePtr py(
        VectorWorks::Scripting::IID_PythonScriptEngine);
    if (!py) {
        return CommandResult::Error("sdk_error", "Failed to acquire IID_PythonScriptEngine");
    }

    const nlohmann::json req_json = {
        {"command", command},
        {"args", args},
    };

    ScopedTempFile req_file, res_file, out_file, err_file;
    if (!req_file.Create("/tmp/vw_mcp_req_") ||
        !res_file.Create("/tmp/vw_mcp_res_") ||
        !out_file.Create("/tmp/vw_mcp_out_") ||
        !err_file.Create("/tmp/vw_mcp_err_")) {
        return CommandResult::Error("internal", "Failed to create temporary IPC files for run_command");
    }
    if (!WriteFileAll(req_file.path, SafeDump(req_json))) {
        return CommandResult::Error("internal", "Failed to write run_command request temp file");
    }

    // Pass only tiny boot config + temp file paths (<512 bytes) through VW's 32 KiB-capped Repository.
    const nlohmann::json boot_json = {
        {"runtime_dir", runtime_dir},
        {"parent_dir", parent_dir},
        {"reload", do_reload},
        {"req_path", req_file.path},
        {"res_path", res_file.path},
        {"out_path", out_file.path},
        {"err_path", err_file.path},
    };

    RepoKeyCleanup cleanup{py, {"vw_mcp_boot"}};
    py->Repository_SetValue(TXString("vw_mcp_boot"), VWVariant(TXString(SafeDump(boot_json))));

    static const char* kBootstrap = R"PY(
import sys, os, io, json, traceback, importlib
import vs

_boot_raw = vs.Rpstr_GetValueStr("vw_mcp_boot", "{}")
_boot = json.loads(_boot_raw) if _boot_raw else {}
_req_path = _boot.get("req_path") or ""
_res_path = _boot.get("res_path") or ""
_out_path = _boot.get("out_path") or ""
_err_path = _boot.get("err_path") or ""

_out_buf = io.StringIO()
_err_buf = io.StringIO()
_orig_out, _orig_err = sys.stdout, sys.stderr
sys.stdout, sys.stderr = _out_buf, _err_buf

try:
    _rt = _boot.get("runtime_dir") or ""
    _parent = _boot.get("parent_dir") or (os.path.dirname(_rt) if _rt else "")
    for _p in (_parent, _rt):
        if _p and _p not in sys.path:
            sys.path.insert(0, _p)
    import dispatcher
    if _boot.get("reload"):
        importlib.reload(dispatcher)
    dispatcher.run_from_file(_req_path, _res_path)
except Exception as _exc:
    if _res_path:
        with open(_res_path, "w", encoding="utf-8") as _wf:
            _wf.write(json.dumps({
                "ok": False,
                "error": {
                    "code": "python_error",
                    "message": str(_exc),
                    "traceback": traceback.format_exc(),
                },
            }, ensure_ascii=False, default=str))
finally:
    sys.stdout, sys.stderr = _orig_out, _orig_err
    if _out_path:
        with open(_out_path, "w", encoding="utf-8") as _of:
            _of.write(_out_buf.getvalue())
    if _err_path:
        with open(_err_path, "w", encoding="utf-8") as _ef:
            _ef.write(_err_buf.getvalue())
)PY";

    VectorWorks::Scripting::CDefaultPythonLogger logger;
    VCOMError err = kVCOMError_NoError;
    {
        SuppressVSErrorsGuard suppress_guard;
        UndoEventGuard undo_guard(wrap_undo, undo_name);
        // MUST use ScriptContext_Begin + ScriptContext_RunEx so VW pushes its
        // internal VS execution context (required by vs.Layer() etc.).
        err = py->ScriptContext_Begin(TXString(kBootstrap), &logger, nullptr);
        if (VCOM_SUCCEEDED(err)) {
            py->ScriptContext_AddPackagePath(TXString(runtime_dir));
            if (!parent_dir.empty()) {
                py->ScriptContext_AddPackagePath(TXString(parent_dir));
            }
            err = py->ScriptContext_RunEx(&logger);
        }
    }

    std::string cap_out, cap_err;
    (void)ReadFileAll(out_file.path, cap_out);
    (void)ReadFileAll(err_file.path, cap_err);
    const std::string merged_out = MergeOutput(cap_out, logger.fOutput.GetStdString());
    const std::string merged_err = MergeOutput(cap_err, logger.fErrors.GetStdString());

    std::string res_raw;
    if (!ReadFileAll(res_file.path, res_raw) || res_raw.empty()) {
        return CommandResult::Error(
            "python_error",
            VCOM_FAILED(err)
                ? ("run_command bootstrap failed with VCOMError " + std::to_string(err))
                : "dispatcher.run_from_file() did not write a response",
            merged_err,
            merged_out,
            merged_err);
    }
    nlohmann::json parsed;
    try {
        parsed = nlohmann::json::parse(res_raw);
    } catch (const std::exception& ex) {
        return CommandResult::Error(
            "internal",
            std::string("Failed to parse vw_mcp_res JSON: ") + ex.what(),
            res_raw,
            merged_out,
            merged_err);
    }

    bool cmd_ok = false;
    std::string unused_err;
    (void)OptBool(parsed, "ok", false, cmd_ok, unused_err);
    if (cmd_ok) {
        nlohmann::json val = parsed.contains("result") ? parsed["result"] : nlohmann::json::object();
        return CommandResult::Success(std::move(val), merged_out, merged_err);
    }

    std::string ecode = "python_error";
    std::string emsg  = "Command '" + command + "' failed";
    std::string etb;
    if (parsed.contains("error") && parsed["error"].is_object()) {
        (void)OptString(parsed["error"], "code", ecode, ecode, unused_err);
        (void)OptString(parsed["error"], "message", emsg, emsg, unused_err);
        (void)OptString(parsed["error"], "traceback", "", etb, unused_err);
    }
    return CommandResult::Error(ecode, emsg, etb, merged_out, merged_err);
}


// Insert a new Door/Window plug-in object into a straight wall, in ONE undo step.
// Python (prepare_opening) creates the loose object without a preferences dialog and sets
// its fields; AddBreak then inserts a copy into the wall and the loose original is deleted.
// ---------------------------------------------------------------------------- doors & windows
//
// insert_opening / edit_openings make every change here in C++, inside ONE undo event. The
// Python commands plan_insert_opening / plan_opening_edit only check and plan, and run BEFORE
// the undo event opens: a Python run closes an open undo event, which split these commands
// into several undo steps (Undo could then leave a wrong drawing). A changed wall or object is
// recorded once with AddBothSwapObject BEFORE it changes (AddAfterSwapObject is for NEW objects,
// AddBeforeSwapObject for objects about to be deleted); a wall's record covers the objects in it.

// The parametric record (Door, Window, ...) of a plug-in object, or nullptr.
MCObjectHandle ParamRecordOf(MCObjectHandle obj) {
    MCObjectHandle r = obj != nullptr ? gSDK->FindAuxObject(obj, recordNode) : nullptr;
    while (r != nullptr) {
        MCObjectHandle f = gSDK->GetDefinition(r);
        if (f != nullptr && gSDK->GetObjectTypeN(f) == kFormatNode && TFormatHandler(f).IsParametric()) return r;
        MCObjectHandle n = gSDK->NextObject(r);
        r = n != nullptr ? gSDK->NextAuxObject(n, recordNode) : nullptr;
    }
    return nullptr;
}

bool GetRecField(MCObjectHandle rec, const std::string& name, std::string& out) {
    if (rec == nullptr) return false;
    TRecordHandler rh(rec);
    const short i = rh.GetFieldIndex(TXString(name));
    if (i == 0) return false;
    TRecordItem item(rh.GetFieldStyle(i));
    if (!rh.GetFieldObject(i, item)) return false;
    TXString s;
    if (!item.GetFieldValueAsString(s)) return false;
    out = s.GetStdString();
    return true;
}

// Sets one field from text. Number fields are tried as a number too (the text parser expects
// the user's locale). Returns "" on success, else which step failed.
std::string SetRecFieldWhy(MCObjectHandle rec, const std::string& name, const std::string& value) {
    if (rec == nullptr) return "no parametric record";
    TRecordHandler rh(rec);
    const short i = rh.GetFieldIndex(TXString(name));
    if (i == 0) return "no such field";
    const EFieldStyle style = rh.GetFieldStyle(i);
    {
        TRecordItem item(style);
        if (!rh.GetFieldObject(i, item)) return "cannot read field";
        if (item.SetFieldValueAsString(TXString(value)) && rh.SetFieldObject(i, item)) return "";
    }
    {
        TRecordItem item(style);
        if (rh.GetFieldObject(i, item) && item.SetFieldValue(TXString(value)) && rh.SetFieldObject(i, item)) return "";
    }
    // Number: parse with '.' and set as a number.
    std::string t = value;
    for (char& c : t) if (c == ',') c = '.';
    std::istringstream is(t);
    is.imbue(std::locale::classic());
    double v = 0.0;
    is >> v;
    if (!is.fail()) {
        TRecordItem item(style);
        if (rh.GetFieldObject(i, item) && item.SetFieldValue(v) && rh.SetFieldObject(i, item)) return "";
    }
    return "value not accepted (style " + std::to_string(static_cast<int>(style)) + ")";
}

bool SetRecField(MCObjectHandle rec, const std::string& name, const std::string& value) {
    return SetRecFieldWhy(rec, name, value).empty();
}

// Sets [[field, value], ...] on obj's parametric record. Returns the first field that failed.
std::string SetPlannedFields(MCObjectHandle obj, const nlohmann::json& fields) {
    MCObjectHandle rec = ParamRecordOf(obj);
    if (!fields.is_array()) return "";
    for (const auto& fv : fields) {
        if (!fv.is_array() || fv.size() != 2 || !fv[0].is_string() || !fv[1].is_string()) continue;
        const std::string name = fv[0].get<std::string>();
        const std::string why = SetRecFieldWhy(rec, name, fv[1].get<std::string>());
        if (!why.empty()) return name + " (" + why + ")";
    }
    return "";
}

// Copies every parametric field from src to dst (same record), except those in skip.
void CopyParamFields(MCObjectHandle src, MCObjectHandle dst, const nlohmann::json& skip) {
    MCObjectHandle rs = ParamRecordOf(src), rd = ParamRecordOf(dst);
    if (rs == nullptr || rd == nullptr) return;
    TRecordHandler hs(rs), hd(rd);
    const short n = hs.GetNumOfFields();
    for (short i = 1; i <= n; ++i) {
        TXString name;
        hs.GetNameOfField(i, name);
        bool skipped = false;
        if (skip.is_array()) {
            for (const auto& s : skip) {
                if (s.is_string() && s.get<std::string>() == name.GetStdString()) skipped = true;
            }
        }
        if (skipped) continue;
        TRecordItem item(hs.GetFieldStyle(i));
        if (hs.GetFieldObject(i, item)) hd.SetFieldObject(i, item);
    }
}

// Copies the records attached to src (other than its parametric record) to dst. Returns how many.
int CopyAttachedRecords(MCObjectHandle src, MCObjectHandle dst) {
    MCObjectHandle param = ParamRecordOf(src);
    std::vector<MCObjectHandle> recs;
    MCObjectHandle r = gSDK->FindAuxObject(src, recordNode);
    while (r != nullptr) {
        if (r != param) recs.push_back(r);
        MCObjectHandle n = gSDK->NextObject(r);
        r = n != nullptr ? gSDK->NextAuxObject(n, recordNode) : nullptr;
    }
    int copied = 0;
    for (MCObjectHandle rec : recs) {
        MCObjectHandle dup = gSDK->DuplicateObject(rec);
        if (dup != nullptr) {
            gSDK->AttachAuxObject(dup, dst);
            ++copied;
        }
    }
    return copied;
}

double ParseVWNumber(std::string s) {
    for (char& c : s) if (c == ',') c = '.';
    std::istringstream is(s);
    is.imbue(std::locale::classic());
    double v = 0.0;
    is >> v;
    return is.fail() ? 0.0 : v;
}

std::string FormatNumber(double v) {
    std::ostringstream os;
    os.imbue(std::locale::classic());
    os.precision(12);
    os << v;
    return os.str();
}

InternalIndex ClassIndexFor(const std::string& name) {
    MCObjectHandle h = gSDK->GetNamedObject(TXString(name));
    if (h != nullptr && gSDK->GetObjectTypeN(h) == kClassDefNode) return gSDK->GetObjectInternalIndex(h);
    return gSDK->AddClass(TXString(name));
}

// Puts a temporary Door/Window into a wall break (AddBreak inserts a copy) and deletes the
// temporary object. Returns the inserted object, or nullptr; idx gets the new break index.
MCObjectHandle InsertIntoWall(MCObjectHandle wall, MCObjectHandle obj, WorldCoord off, SymbolBreakType brk, short& idx) {
    brk.theSymbol = obj;
    idx = gSDK->AddBreak(wall, off, kSymbolBreak, &brk);
    MCObjectHandle inserted = (brk.theSymbol != obj) ? brk.theSymbol : nullptr;
    if (inserted == nullptr) {
        gSDK->ForEachBreakN(wall, [&](MCObjectHandle h, Sint32 index, WorldCoord, Sint32 type, void* data) -> bool {
            if (index == idx && type == kSymbolBreak) {
                auto* sb = static_cast<SymbolBreakType*>(data);
                inserted = (sb != nullptr && sb->theSymbol != nullptr) ? sb->theSymbol : h;
                return true;  // stop
            }
            return false;
        });
    }
    if (inserted != nullptr && inserted != obj) gSDK->DeleteObject(obj, false);
    return inserted;
}

// Finds the wall break that holds obj. Returns false if obj is not in a break of this wall.
bool FindBreakOf(MCObjectHandle wall, MCObjectHandle obj, short& index, WorldCoord& off, SymbolBreakType& out) {
    bool found = false;
    gSDK->ForEachBreakN(wall, [&](MCObjectHandle h, Sint32 i, WorldCoord o, Sint32 type, void* data) -> bool {
        if (type != kSymbolBreak) return false;
        auto* sb = static_cast<SymbolBreakType*>(data);
        if (h == obj || (sb != nullptr && sb->theSymbol == obj)) {
            index = static_cast<short>(i);
            off = o;
            if (sb != nullptr) out = *sb;
            found = true;
            return true;  // stop
        }
        return false;
    });
    return found;
}

// A temporary (not undo-recorded) plug-in object; it is deleted once AddBreak has copied it.
MCObjectHandle NewTempObject(const std::string& record, double x, double y, double angle) {
    return gSDK->CreateCustomObject(TXString(record), WorldPt(x, y), angle, true);
}

CommandResult PlanStep(const std::string& command, const nlohmann::json& args, const nlohmann::json& params,
                       const std::string& bundle_runtime_dir) {
    nlohmann::json run = {{"command", command}, {"args", args}, {"wrap_undo", false}};
    if (params.contains("runtime_dir")) run["runtime_dir"] = params["runtime_dir"];
    CommandResult r = CmdRunCommand(run, bundle_runtime_dir);
    // The first door/window in a drawing makes the plan step add the Door/Window definition,
    // which leaves an undo event open (and Vectorworks busy). Close it as its own step, so the
    // change that follows gets its own undo event.
    if (gSDK->IsCurrentlyBuildingAnUndoEvent()) gSDK->EndUndoEvent();
    return r;
}

CommandResult CmdInsertOpening(const nlohmann::json& params, const std::string& bundle_runtime_dir) {
    if (!params.contains("args") || !params["args"].is_object()) {
        return CommandResult::Error("invalid_params", "'args' must be a JSON object");
    }
    const nlohmann::json& args = params["args"];
    std::string wall_uuid, undo_name, perr;
    bool flip = false, right_side = false;
    if (!OptString(args, "wall_uuid", "", wall_uuid, perr) ||
        !OptBool(args, "flip", false, flip, perr) ||
        !OptBool(args, "right_side", false, right_side, perr) ||
        !OptString(params, "undo_name", std::string("AI: insert opening"), undo_name, perr)) {
        return CommandResult::Error("invalid_params", perr);
    }
    if (!args.contains("offset") || !args["offset"].is_number()) {
        return CommandResult::Error("invalid_params", "'offset' (number, distance along the wall) is required");
    }
    const double offset = args["offset"].get<double>();
    double elevation = 0.0;
    if (args.contains("elevation") && args["elevation"].is_number()) elevation = args["elevation"].get<double>();

    // 1. Plan (Python, read-only; before the undo event opens).
    CommandResult plan = PlanStep("plan_insert_opening", args, params, bundle_runtime_dir);
    if (!plan.ok) return plan;
    const nlohmann::json& pl = plan.result;
    MCObjectHandle wall = gSDK->GetObjectByUuid(TXString(wall_uuid));
    if (wall == nullptr || gSDK->GetObjectTypeN(wall) != kWallNode) {
        return CommandResult::Error("invalid_params", "object " + wall_uuid + " is not a straight wall");
    }

    // 2. Change (C++ only), one undo event.
    UndoEventGuard undo_guard(true, undo_name);
    gSDK->AddBothSwapObject(wall);
    const auto& pt = pl["point"];
    MCObjectHandle obj = NewTempObject(pl.value("record", std::string()), pt[0].get<double>(), pt[1].get<double>(),
                                       pl.value("angle", 0.0));
    if (obj == nullptr) {
        return CommandResult::Error("internal", "Vectorworks could not create a " + pl.value("record", std::string()));
    }
    const std::string bad = SetPlannedFields(obj, pl["fields"]);
    if (!bad.empty()) {
        gSDK->DeleteObject(obj, false);
        return CommandResult::Error("internal", "could not set the field " + bad);
    }
    if (pl.contains("window_bottom")) {
        // Head of window = bottom + the window's height (its own default if no height was given).
        std::string h;
        GetRecField(ParamRecordOf(obj), "OverallHeight", h);
        SetRecField(ParamRecordOf(obj), "Elevation",
                    FormatNumber(pl["window_bottom"].get<double>() + ParseVWNumber(h)));
    }
    if (pl.contains("class_name")) gSDK->SetObjectClass(obj, ClassIndexFor(pl["class_name"].get<std::string>()));
    gSDK->ResetObject(obj);

    SymbolBreakType brk;
    brk.height = elevation;
    brk.flipH = flip;
    brk.rightSide = right_side;
    short idx = -1;
    MCObjectHandle inserted = InsertIntoWall(wall, obj, offset, brk, idx);
    if (inserted == nullptr) gSDK->DeleteObject(obj, false);
    gSDK->ResetObject(wall);
    if (inserted != nullptr) gSDK->ResetObject(inserted);
    if (inserted == nullptr) {
        return CommandResult::Error("internal", "AddBreak did not insert the object into the wall");
    }

    TXString new_uuid;
    gSDK->GetObjectUuid(inserted, new_uuid);
    nlohmann::json res = {{"uuid", new_uuid.GetStdString()}, {"kind", pl.value("kind", std::string())},
                          {"wall_uuid", wall_uuid}, {"wall_length", pl.value("wall_length", 0.0)},
                          {"offset", offset}, {"elevation", elevation}, {"break_index", idx},
                          {"set", pl.contains("set") ? pl["set"] : nlohmann::json::array()}};
    return CommandResult::Success(std::move(res), plan.stdout_str, plan.stderr_str);
}

// edit_openings: change doors/windows in one undo step. Objects get their new fields in place;
// a door/window inside a wall that gets a new width/height is replaced by a copy at the new
// size (Vectorworks does not resize an in-wall object from a script). The copy keeps the
// fields, class, attached records and the wall break settings; it gets a new uuid.
CommandResult CmdEditOpenings(const nlohmann::json& params, const std::string& bundle_runtime_dir) {
    if (!params.contains("args") || !params["args"].is_object()) {
        return CommandResult::Error("invalid_params", "'args' must be a JSON object");
    }
    std::string undo_name, perr;
    if (!OptString(params, "undo_name", std::string("AI: edit doors/windows"), undo_name, perr)) {
        return CommandResult::Error("invalid_params", perr);
    }

    // 1. Plan (Python, read-only; before the undo event opens).
    CommandResult plan = PlanStep("plan_opening_edit", params["args"], params, bundle_runtime_dir);
    if (!plan.ok) return plan;
    const nlohmann::json items = plan.result.contains("items") ? plan.result["items"] : nlohmann::json::array();

    struct Item { nlohmann::json plan; MCObjectHandle obj; MCObjectHandle wall; };
    std::vector<Item> todo;
    std::vector<MCObjectHandle> walls;
    for (const auto& it : items) {
        const std::string u = it.value("uuid", std::string());
        MCObjectHandle obj = gSDK->GetObjectByUuid(TXString(u));
        MCObjectHandle wall = nullptr;
        if (it.contains("wall_uuid")) wall = gSDK->GetObjectByUuid(TXString(it["wall_uuid"].get<std::string>()));
        if (obj == nullptr || (it.contains("wall_uuid") && wall == nullptr)) {
            return CommandResult::Error("internal", "could not resolve " + u);
        }
        if (wall != nullptr && std::find(walls.begin(), walls.end(), wall) == walls.end()) walls.push_back(wall);
        todo.push_back({it, obj, wall});
    }

    // 2. Change (C++ only), one undo event. Each wall is recorded once, before any change.
    UndoEventGuard undo_guard(true, undo_name);
    for (MCObjectHandle w : walls) gSDK->AddBothSwapObject(w);
    auto finish_walls = [&]() {
        for (MCObjectHandle w : walls) gSDK->ResetObject(w);
    };

    nlohmann::json openings = nlohmann::json::array();
    nlohmann::json replaced = nlohmann::json::array();
    for (auto& t : todo) {
        const std::string u = t.plan.value("uuid", std::string());
        nlohmann::json row = {{"uuid", u}, {"kind", t.plan.value("kind", std::string())},
                              {"changed", t.plan.contains("changed") ? t.plan["changed"] : nlohmann::json::array()}};
        if (t.plan.value("mode", std::string()) != "replace") {
            if (t.wall == nullptr) gSDK->AddBothSwapObject(t.obj);
            const std::string bad = SetPlannedFields(t.obj, t.plan["fields"]);
            gSDK->ResetObject(t.obj);
            if (!bad.empty()) {
                finish_walls();
                return CommandResult::Error("internal", "could not set the field " + bad + " on " + u +
                                            "; earlier changes in this call can be undone with vw_undo");
            }
            openings.push_back(row);
            continue;
        }

        short old_idx = -1;
        WorldCoord off = 0.0;
        SymbolBreakType brk;
        if (!FindBreakOf(t.wall, t.obj, old_idx, off, brk)) {
            finish_walls();
            return CommandResult::Error("internal", "could not find the wall break of " + u +
                                        "; earlier changes in this call can be undone with vw_undo");
        }
        const nlohmann::json pt = t.plan.contains("point") ? t.plan["point"] : nlohmann::json::array({0.0, 0.0});
        MCObjectHandle copy = NewTempObject(t.plan.value("record", std::string()), pt[0].get<double>(),
                                            pt[1].get<double>(), t.plan.value("angle", 0.0));
        if (copy == nullptr) {
            finish_walls();
            return CommandResult::Error("internal", "Vectorworks could not create the copy of " + u);
        }
        CopyParamFields(t.obj, copy, t.plan["skip"]);
        gSDK->SetObjectClass(copy, gSDK->GetObjectClass(t.obj));
        const int recs = CopyAttachedRecords(t.obj, copy);
        const std::string bad = SetPlannedFields(copy, t.plan["fields"]);
        if (!bad.empty()) {
            gSDK->DeleteObject(copy, false);
            finish_walls();
            return CommandResult::Error("internal", "could not set the field " + bad + " on the copy of " + u);
        }
        gSDK->ResetObject(copy);

        // Insert the copy first, so a failure leaves the original in place.
        short new_idx = -1;
        MCObjectHandle inserted = InsertIntoWall(t.wall, copy, off, brk, new_idx);
        if (inserted == nullptr) {
            gSDK->DeleteObject(copy, false);
            finish_walls();
            return CommandResult::Error("internal", "AddBreak did not insert the resized copy of " + u);
        }
        // Then remove the original's break (its index may have moved) and the original.
        short idx_now = -1;
        WorldCoord off_now = 0.0;
        SymbolBreakType unused;
        if (FindBreakOf(t.wall, t.obj, idx_now, off_now, unused)) gSDK->DeleteBreak(t.wall, idx_now);
        if (gSDK->GetObjectByUuid(TXString(u)) != nullptr) gSDK->DeleteObject(t.obj, false);
        gSDK->ResetObject(inserted);

        TXString new_uuid;
        gSDK->GetObjectUuid(inserted, new_uuid);
        replaced.push_back({{"old_uuid", u}, {"new_uuid", new_uuid.GetStdString()},
                            {"wall_uuid", t.plan.value("wall_uuid", std::string())}, {"offset", off},
                            {"records_copied", recs}});
        row["uuid"] = new_uuid.GetStdString();
        row["replaced_uuid"] = u;
        openings.push_back(row);
    }
    finish_walls();
    nlohmann::json res = {{"count", openings.size()}, {"openings", openings}, {"replaced", replaced}};
    return CommandResult::Success(std::move(res), plan.stdout_str, plan.stderr_str);
}

} // namespace

std::string ReadBundleRuntimeDir(const std::string& bundle_resources_dir) {
    if (bundle_resources_dir.empty()) return "";
    std::ifstream ifs(bundle_resources_dir + "/runtime_dir.txt");
    if (!ifs.is_open()) return "";
    std::string line;
    if (std::getline(ifs, line)) {
        return Trim(line);
    }
    return "";
}

std::string ResolveRuntimeDir(
    const nlohmann::json& params,
    const std::string& bundle_runtime_dir)
{
    if (params.is_object() && params.contains("runtime_dir") && params["runtime_dir"].is_string()) {
        const std::string p = ExpandHomePath(params["runtime_dir"].get<std::string>());
        if (!p.empty()) return p;
    }
    if (const char* env = std::getenv(kEnvRuntimeDir); env && env[0]) {
        const std::string p = ExpandHomePath(env);
        if (!p.empty()) return p;
    }
    if (!bundle_runtime_dir.empty()) {
        const std::string p = ExpandHomePath(bundle_runtime_dir);
        if (!p.empty()) return p;
    }
    return ExpandHomePath(kFallbackRuntimeDir);
}

CommandResult ExecuteNativeCommandOnMainThread(
    const std::string& method,
    const nlohmann::json& params,
    const std::string& bundle_runtime_dir)
{
    if (gSDK == nullptr) {
        return CommandResult::Error("sdk_error", "Vectorworks gSDK pointer is not initialized");
    }

    if (method == "host_info")                return CmdHostInfo();

    // Most Vectorworks calls crash the app (SIGSEGV) when no drawing is open, e.g.
    // right after launch on the welcome screen. Refuse those methods cleanly instead.
    // Exempt: host_info, do_menu (File > New / Open work without a drawing) and the
    // viewport auto-updater (its pass already skips when there is no document).
    // Scripts that open or create a drawing themselves can pass allow_no_document=true.
    const bool exempt = method == "do_menu" ||
                        method == "get_viewport_auto_update" ||
                        method == "set_viewport_auto_update";
    const bool override_guard = params.is_object() && params.contains("allow_no_document") &&
                                params["allow_no_document"].is_boolean() &&
                                params["allow_no_document"].get<bool>();
    if (!exempt && !override_guard && !HasOpenDocument()) {
        return CommandResult::Error(
            "no_document",
            "No drawing is open in Vectorworks. Open or create a drawing, then try again.");
    }

    if (method == "capture_viewport")         return CmdCaptureViewport(params);
    if (method == "export_pdf")               return CmdExportPdf(params);
    if (method == "export_dwg")               return CmdExportDwg(params);
    if (method == "export_ifc")               return CmdExportIfc(params);
    if (method == "set_view")                 return CmdSetView(params);
    if (method == "set_render_mode")      return CmdSetRenderMode(params);
    if (method == "list_saved_views")     return CmdListSavedViews();
    if (method == "restore_saved_view")   return CmdRestoreSavedView(params);
    if (method == "do_menu")              return CmdDoMenu(params);
    if (method == "set_tool")             return CmdSetTool(params);
    if (method == "execute_python")           return CmdExecutePython(params);
    if (method == "execute_vectorscript")     return CmdExecuteVectorScript(params);
    if (method == "run_command")              return CmdRunCommand(params, bundle_runtime_dir);
    if (method == "insert_opening")           return CmdInsertOpening(params, bundle_runtime_dir);
    if (method == "edit_openings")            return CmdEditOpenings(params, bundle_runtime_dir);
    if (method == "get_viewport_auto_update") return CommandResult::Success(GetViewportAutoUpdater().GetStateJson());
    if (method == "set_viewport_auto_update") {
        bool run_now = false;
        std::string err = GetViewportAutoUpdater().Configure(params, run_now);
        if (!err.empty()) return CommandResult::Error("invalid_params", err);
        if (run_now) GetViewportAutoUpdater().RunPassOnMainThread(/*check_mouse_and_modal=*/false);
        return CommandResult::Success(GetViewportAutoUpdater().GetStateJson());
    }

    return CommandResult::Error("invalid_params", "Unknown method: " + method);
}

} // namespace vwmcp
