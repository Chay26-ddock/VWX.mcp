"""Repository-backed command dispatcher for VectorworksMCP.vwlibrary.

Called from NativeCommands.mm via IPythonScriptEngine:
    import dispatcher
    dispatcher.run_from_repository()

Reads JSON from vs.Rpstr_GetValueStr("vw_mcp_req", "") and writes JSON to
vs.Rpstr_SetValueStr("vw_mcp_res", ...).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import importlib
import json
import os
import traceback
import vs

try:
    from . import vw_utils
    from . import cmd_scene
    from . import cmd_draw
    from . import cmd_modify
    from . import cmd_arch
    from . import cmd_io
    from . import cmd_stats
    from . import cmd_worksheet
    from . import cmd_space
    from . import cmd_opening
    from . import cmd_spec
    from . import cmd_health
    from . import cmd_planning
except ImportError:
    import vw_utils
    import cmd_scene
    import cmd_draw
    import cmd_modify
    import cmd_arch
    import cmd_io
    import cmd_stats
    import cmd_worksheet
    import cmd_space
    import cmd_opening
    import cmd_spec
    import cmd_health
    import cmd_planning

REQ_KEY = "vw_mcp_req"
RES_KEY = "vw_mcp_res"

_SUBMODULES = (vw_utils, cmd_scene, cmd_draw, cmd_modify, cmd_arch, cmd_io, cmd_stats, cmd_worksheet, cmd_space, cmd_opening, cmd_spec, cmd_health, cmd_planning)
COMMANDS = vw_utils.COMMANDS


def reload_runtime():
    """Reload vw_utils and all command modules in dependency order."""
    global COMMANDS
    vw_utils.COMMANDS.clear()
    vw_utils.MUTATING_COMMANDS.clear()
    importlib.reload(vw_utils)
    for mod in (cmd_scene, cmd_draw, cmd_modify, cmd_arch, cmd_io, cmd_stats, cmd_worksheet, cmd_space, cmd_opening, cmd_spec, cmd_health, cmd_planning):
        importlib.reload(mod)
    COMMANDS = vw_utils.COMMANDS


if globals().get("_DISPATCHER_INITIALIZED"):
    reload_runtime()
_DISPATCHER_INITIALIZED = True


def _json_default(obj):
    try:
        return str(obj)
    except Exception:
        return repr(obj)


def _error_payload(code, message, tb=""):
    return {
        "ok": False,
        "error": {
            "code": str(code),
            "message": str(message),
            "traceback": str(tb),
        },
    }


def dispatch(cmd_name, args=None):
    """Execute one registered command with layer/class snapshot+restore and ReDrawAll."""
    args = dict(args) if isinstance(args, dict) else {}
    if args.pop("_reload", False) or os.environ.get("VW_MCP_RELOAD") == "1":
        reload_runtime()

    fn = vw_utils.COMMANDS.get(cmd_name)
    if fn is None:
        return _error_payload(
            "invalid_params",
            "unknown vw_runtime command: '%s'" % cmd_name,
        )

    ctx = vw_utils.CTX
    ctx.reset()
    try:
        ah = vs.ActLayer()
        ctx.orig_layer = vs.GetLName(ah) if ah else None
    except Exception:
        ctx.orig_layer = None
    try:
        ctx.orig_class = vs.ActiveClass()
    except Exception:
        ctx.orig_class = None

    try:
        result = fn(args)
        return {"ok": True, "result": result if result is not None else {}}
    except ValueError as e:
        return _error_payload("invalid_params", str(e), traceback.format_exc())
    except Exception as e:
        return _error_payload("python_error", str(e), traceback.format_exc())
    finally:
        try:
            if ctx.orig_class and not ctx.keep_active_class:
                try:
                    cur_class = vs.ActiveClass()
                except Exception:
                    cur_class = None
                if cur_class != ctx.orig_class and ctx.orig_class in vw_utils._class_list():
                    vs.NameClass(ctx.orig_class)
        except Exception:
            pass
        try:
            if ctx.orig_layer and not ctx.keep_active_layer:
                try:
                    cur_lh = vs.ActLayer()
                    cur_layer = vs.GetLName(cur_lh) if cur_lh else None
                except Exception:
                    cur_layer = None
                if cur_layer != ctx.orig_layer and vs.GetLayerByName(ctx.orig_layer):
                    vs.Layer(ctx.orig_layer)
        except Exception:
            pass
        if ctx.changed:
            try:
                vs.ReDrawAll()
            except Exception:
                pass


def _execute_raw_json(raw, source_desc):
    """Parse raw JSON request string, dispatch command, and return (payload_dict, json_str)."""
    try:
        if not raw:
            payload = _error_payload("invalid_params", "empty request from %s" % source_desc)
        else:
            req = json.loads(raw)
            if not isinstance(req, dict):
                payload = _error_payload("invalid_params", "request JSON must be an object")
            else:
                cmd_name = req.get("command", "")
                args = req.get("args") or {}
                payload = dispatch(cmd_name, args)
    except Exception as e:
        payload = _error_payload("internal", "dispatcher failure: %s" % e, traceback.format_exc())

    res_json = json.dumps(payload, ensure_ascii=False, default=_json_default)
    return payload, res_json


def run_from_file(req_path, res_path):
    """File-backed entry point invoked by C++ NativeCommands::run_command (no 32 KiB limit)."""
    try:
        with open(req_path, "r", encoding="utf-8") as f:
            raw = f.read()
        _payload, res_json = _execute_raw_json(raw, "file '%s'" % req_path)
    except Exception as e:
        payload = _error_payload("internal", "failed reading request file: %s" % e, traceback.format_exc())
        res_json = json.dumps(payload, ensure_ascii=False, default=_json_default)

    with open(res_path, "w", encoding="utf-8") as f:
        f.write(res_json)


def run_from_repository():
    """Repository-backed entry point (legacy / small payloads <= 32 KiB)."""
    try:
        raw = vs.Rpstr_GetValueStr(REQ_KEY, "")
        payload, res_json = _execute_raw_json(raw, "repository key '%s'" % REQ_KEY)
    except Exception as e:
        payload = _error_payload("internal", "dispatcher failure: %s" % e, traceback.format_exc())
        res_json = json.dumps(payload, ensure_ascii=False, default=_json_default)

    vs.Rpstr_SetValueStr(RES_KEY, res_json)
    return payload
