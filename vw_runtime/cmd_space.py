"""Space (room) commands (3 commands: 1 read-only, 2 mutating).

Spaces are Vectorworks 'Space' plug-in objects (record 'Space'). Findings from live tests
on Vectorworks 2026, which shape this module:

- A Space recalculates only after the script returns, so in the call that creates or edits
  it the 'Area' field is stale. Areas are therefore computed here from the boundary
  polygon (shoelace formula) and returned as floats in m2, next to Vectorworks' own
  display text (which follows the user's locale, e.g. "8,25m²").
- The space number must be written to the 'Number' field; '11_Number' is derived from it.
- Heights follow the layer/story settings and are reset on recalculation, so height fields
  are refused instead of silently ignored.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import vs

try:
    from .vw_utils import CTX, command, doc_to_m, get_obj_by_uuid, get_units_info, get_uuid, guard_layer, is_reserved_layer, _build_poly
except ImportError:  # executed as a top-level module inside Vectorworks
    from vw_utils import CTX, command, doc_to_m, get_obj_by_uuid, get_units_info, get_uuid, guard_layer, is_reserved_layer, _build_poly

REC = "Space"
T_PLUGIN = 86  # parametric (plug-in) object
MAX_SPACES = 2000
MAX_POINTS = 1000

# Fields Vectorworks recalculates from the layer/story; writing them has no lasting effect.
HEIGHT_FIELDS = frozenset([
    "11_Net Height", "11_Gross Height", "NetElevTopBoundNum", "GrossElevTopBoundNum",
    "NetElevBottomBoundNum", "GrossElevBottomBoundNum", "Extrusion Height", "Floor2Floor Height",
    "DefaultGrossHeight", "DefaultCeilingHeight",
])
# Fields Vectorworks computes itself.
COMPUTED_FIELDS = frozenset([
    "Area", "Gross Area", "11_Area", "11_Gross Area", "Perim", "11_Perim", "MeasuredNetArea",
    "MeasuredNetAreaNum", "11_Number", "11_NameDisplay", "11_Room Dimensions", "11_Volume",
])


# --------------------------------------------------------------------------- helpers


def _field_names():
    rec = vs.GetObject(REC)
    if not rec:
        return set()
    return set(vs.GetFldName(rec, i) for i in range(1, int(vs.NumFields(rec)) + 1))


def _get_space(uuid):
    h = get_obj_by_uuid(uuid)
    rec = vs.GetParametricRecord(h) if vs.GetTypeN(h) == T_PLUGIN else None
    if not rec or vs.GetName(rec) != REC:
        raise ValueError("object %s is not a Space" % uuid)
    return h


def _boundary(h):
    """Return ([(x, y), ...], has_curves) of the space's boundary path, in document units."""
    path = vs.GetCustomObjectPath(h)
    if not path:
        return [], False
    pts, curved = [], False
    for i in range(1, int(vs.GetVertNum(path)) + 1):
        v = vs.GetPolylineVertex(path, i)
        pts.append((float(v[0][0]), float(v[0][1])))
        if int(v[1]) != 0:
            curved = True
    return pts, curved


def _shoelace(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def _perimeter(pts):
    p = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        p += ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    return p


def _geometry(h, units):
    pts, curved = _boundary(h)
    if len(pts) < 3:
        return {"area_m2": None, "perimeter_m": None, "vertices": len(pts)}
    unit_to_m = units.get("unit_to_m") or 1.0
    out = {
        "area_m2": round(_shoelace(pts) * unit_to_m * unit_to_m, 4),
        "perimeter_m": round(_perimeter(pts) * unit_to_m, 4),
        "vertices": len(pts),
    }
    if curved:
        out["area_note"] = "boundary has curved vertices; area_m2 uses straight segments, see area_text"
    return out


def _check_fields(fields, known):
    if not fields:
        return {}
    if not isinstance(fields, dict):
        raise ValueError("'fields' must be an object of {field name: value}")
    for k in fields:
        if k in HEIGHT_FIELDS:
            raise ValueError(
                "'%s' cannot be set: Space heights follow the layer/story settings and Vectorworks "
                "resets them. Change the layer elevation/wall height or the Space in the Object Info palette." % k
            )
        if k in COMPUTED_FIELDS:
            raise ValueError("'%s' is computed by Vectorworks and cannot be set (use 'name'/'number')" % k)
        if known and k not in known:
            raise ValueError("the Space record has no field '%s'" % k)
    return fields


def _apply(h, name, number, fields):
    changed = []
    if name is not None:
        vs.SetRField(h, REC, "11_Name", str(name))
        changed.append("name")
    if number is not None:
        vs.SetRField(h, REC, "Number", str(number))
        vs.SetRField(h, REC, "NumberLabelText", str(number))
        changed.append("number")
    for k, v in fields.items():
        if isinstance(v, bool):
            v = "True" if v else "False"
        vs.SetRField(h, REC, k, "" if v is None else str(v))
        changed.append(k)
    return changed


def _summary(h, units, extra_fields=()):
    out = {
        "uuid": get_uuid(h),
        "name": vs.GetRField(h, REC, "11_Name"),
        "number": vs.GetRField(h, REC, "Number"),
        "layer": vs.GetLName(vs.GetLayer(h)),
        "class": vs.GetClass(h),
        "area_text": vs.GetRField(h, REC, "Area"),
        "gross_area_text": vs.GetRField(h, REC, "Gross Area"),
        "net_height_text": vs.GetRField(h, REC, "11_Net Height"),
    }
    out.update(_geometry(h, units))
    for f in extra_fields:
        out.setdefault("fields", {})[f] = vs.GetRField(h, REC, f)
    return out


# --------------------------------------------------------------------------- commands


@command("list_spaces", mutating=False)
def cmd_list_spaces(p):
    """List Space objects from Design Layers (Model) with name, number, numeric area (m2), layer and totals per layer."""
    layer = p.get("layer")
    only_layers = set(str(x) for x in (p.get("layers") or []) if str(x).strip())
    include_existing = bool(p.get("include_existing", False))
    extra = p.get("include_fields") or []
    if not isinstance(extra, list):
        raise ValueError("'include_fields' must be a list of Space field names")
    known = _field_names()
    for f in extra:
        if known and f not in known:
            raise ValueError("the Space record has no field '%s'" % f)
    crit = "(PON='Space')"
    if layer:
        crit = "((PON='Space') & (L='%s'))" % str(layer).replace("'", "")
    raw_handles = []
    vs.ForEachObject(lambda h: raw_handles.append(h), crit)

    # Strictly keep Space objects living on Design Layers (never Sheet Layers or Viewport annotations)
    handles = []
    design_layers_seen = set()
    for h in raw_handles:
        lh = None
        lname = ""
        try:
            lh = vs.GetLayer(h)
            lname = vs.GetLName(lh) or ""
        except Exception:
            pass
        is_sheet = False
        if lh is not None and hasattr(vs, "GetObjectVariableInt"):
            try:
                is_sheet = int(vs.GetObjectVariableInt(lh, 154)) == 2
            except Exception:
                is_sheet = False
        if is_sheet:
            continue
        if not include_existing and not layer and is_reserved_layer(lname):
            continue
        if only_layers and lname not in only_layers:
            continue
        handles.append(h)
        if lname:
            design_layers_seen.add(lname)

    units = get_units_info()
    spaces = [_summary(h, units, extra) for h in handles[:MAX_SPACES]]
    per_layer = {}
    for s in spaces:
        per_layer[s["layer"]] = round(per_layer.get(s["layer"], 0.0) + (s.get("area_m2") or 0.0), 4)
    return {
        "count": len(handles),
        "truncated": len(handles) > MAX_SPACES,
        "total_area_m2": round(sum(s.get("area_m2") or 0.0 for s in spaces), 4),
        "area_m2_by_layer": per_layer,
        "source_layer_kind": "design_layers",
        "design_layers_scanned": sorted(design_layers_seen),
        "spaces": spaces,
    }


@command("create_space")
def cmd_create_space(p):
    """Create a Space from a closed outline. points: [[x, y], ...] in document units."""
    points = p.get("points")
    if not isinstance(points, list) or not (3 <= len(points) <= MAX_POINTS):
        raise ValueError("'points' must be a list of 3 to %d [x, y] points (document units)" % MAX_POINTS)
    fields = _check_fields(p.get("fields"), _field_names())
    layer = p.get("layer")
    if layer:
        if not vs.GetLayerByName(str(layer)):
            raise ValueError("no layer named '%s' (use vw_list_layers)" % layer)
        CTX.goto_layer(str(layer))
    else:
        CTX.goto_layer(None)  # refuses the reserved existing-situation layer
    poly = _build_poly(points, closed=True)
    if not poly:
        raise ValueError("Vectorworks could not build the outline polygon")
    h = vs.CreateCustomObjectPath(REC, poly, None)
    if not h:
        raise ValueError("Vectorworks could not create a Space (is the Space plug-in available?)")
    cls = p.get("class_name")
    if cls:
        CTX.ensure_class(str(cls))
        vs.SetClass(h, str(cls))
    _apply(h, p.get("name"), p.get("number"), fields)
    vs.ResetObject(h)
    units = get_units_info()
    out = {
        "uuid": get_uuid(h),
        "name": p.get("name"),
        "number": p.get("number"),
        "layer": vs.GetLName(vs.GetLayer(h)),
        "class": vs.GetClass(h),
    }
    out.update(_geometry(h, units))
    return out


@command("set_space_fields")
def cmd_set_space_fields(p):
    """Rename/renumber Spaces or set other Space fields (occupancy, finishes, description, ...)."""
    uuids = p.get("uuids")
    if isinstance(uuids, str):
        uuids = [uuids]
    if not isinstance(uuids, list) or not uuids:
        raise ValueError("'uuids' must be a non-empty list of Space uuids (from vw_list_spaces)")
    name, number = p.get("name"), p.get("number")
    fields = _check_fields(p.get("fields"), _field_names())
    if name is None and number is None and not fields:
        raise ValueError("nothing to change: give name, number or fields")
    if len(uuids) > 1 and (name is not None or number is not None):
        raise ValueError("name/number apply to one Space at a time; pass a single uuid")
    handles = [_get_space(u) for u in uuids]
    for h in handles:
        guard_layer(vs.GetLName(vs.GetLayer(h)))
    out = []
    for u, h in zip(uuids, handles):
        changed = _apply(h, name, number, fields)
        vs.ResetObject(h)
        out.append({"uuid": u, "changed": changed})
    return {"count": len(out), "spaces": out}
