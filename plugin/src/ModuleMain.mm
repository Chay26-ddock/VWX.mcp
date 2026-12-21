#ifndef RELEASE_BLD
#define RELEASE_BLD
#endif
#include "VectorworksSDK.h"

#include "BridgeServer.h"
#include "JsonProtocol.h"

#include <dlfcn.h>
#include <string>

const char* DefaultPluginVWRIdentifier() {
    return "VectorworksMCP";
}

extern "C" Sint32 GS_EXTERNAL_ENTRY plugin_module_ver() {
    return SDK_VERSION;
}

namespace {

// {9B43E612-8D7A-4F6B-A3C9-4E81C62A5B09}
static const VWIID IID_MCPBridgeSupport = {
    0x9b43e612, 0x8d7a, 0x4f6b,
    { 0xa3, 0xc9, 0x4e, 0x81, 0xc6, 0x2a, 0x5b, 0x09 }
};

std::string LocateBundleResourcesDir() {
    Dl_info info{};
    if (::dladdr(reinterpret_cast<const void*>(&plugin_module_ver), &info) == 0 || !info.dli_fname) {
        return "";
    }
    // dli_fname is "<bundle>.vwlibrary/Contents/MacOS/VectorworksMCP"
    std::string p(info.dli_fname);
    const std::size_t slash1 = p.find_last_of('/');
    if (slash1 == std::string::npos) return "";
    p.resize(slash1); // .../Contents/MacOS
    const std::size_t slash2 = p.find_last_of('/');
    if (slash2 == std::string::npos) return "";
    p.resize(slash2); // .../Contents
    return p + "/Resources";
}

class CMCPBridgeSupport : public VCOMImmediateImpl<VectorWorks::Extension::IObjUpdateSupport> {
public:
    explicit CMCPBridgeSupport(CallBackPtr) {}

    virtual ~CMCPBridgeSupport() {
        vwmcp::GetBridgeServer().Stop();
    }

    virtual void VCOM_CALLTYPE Init(VectorWorks::Extension::IObjUpdateSupportContext* pContext) override {
        vwmcp::LogInfo("CMCPBridgeSupport::Init called");
        if (pContext != nullptr) {
            pContext->AcceptNotification(kNotifyBeforeApplicationQuit);
            pContext->AcceptNotification(kNotifyApplicationShutdown);
        }
        const std::string res_dir = LocateBundleResourcesDir();
        if (!vwmcp::GetBridgeServer().Start(res_dir)) {
            vwmcp::LogError("CMCPBridgeSupport::Init failed to start BridgeServer");
        }
    }

    virtual void VCOM_CALLTYPE OnNotification(VectorWorks::Extension::IObjUpdateSupportContext* pContext) override {
        if (pContext == nullptr) return;
        StatusID whichChange = 0;
        StatusData additionalData = 0;
        pContext->GetNotification(whichChange, additionalData);
        if (whichChange == kNotifyBeforeApplicationQuit ||
            whichChange == kNotifyApplicationShutdown) {
            vwmcp::GetBridgeServer().Stop();
        }
    }
};

} // namespace

extern "C" Sint32 GS_EXTERNAL_ENTRY plugin_module_main(
    Sint32 action,
    void* moduleInfo,
    const VWIID& iid,
    IVWUnknown*& inOutInterface,
    CallBackPtr cbp)
{
    ::GS_InitializeVCOM(cbp);

    Sint32 reply = 0L;

    if (action == kPluginModuleInit) {
        vwmcp::LogInfo("plugin_module_main: kPluginModuleInit (SDK_VERSION=" + std::to_string(SDK_VERSION) + ")");
    } else if (action == kVCOMRegisterInterfaces) {
        vwmcp::LogInfo("plugin_module_main: kVCOMRegisterInterfaces");
    } else if (action == kVCOMQueryInterface && iid == IID_MCPBridgeSupport) {
        vwmcp::LogInfo("plugin_module_main: kVCOMQueryInterface (IID_MCPBridgeSupport)");
    } else if (action == kPluginModuleDeinit) {
        vwmcp::LogInfo("plugin_module_main: kPluginModuleDeinit");
        vwmcp::GetBridgeServer().Stop();
    }

    using namespace VWFC::PluginSupport;
    REGISTER_Interface<CMCPBridgeSupport>(
        VectorWorks::Extension::GROUPID_ObjUpdateSupport,
        IID_MCPBridgeSupport,
        action,
        moduleInfo,
        iid,
        inOutInterface,
        cbp,
        reply);

    return reply;
}
