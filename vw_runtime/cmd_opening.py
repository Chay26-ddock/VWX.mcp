"""Door and window commands (4 commands: 3 read-only, 1 mutating).

Doors and windows are the Vectorworks 'Door' and 'Window' plug-in objects. Findings from
live tests on Vectorworks 2026 that shape this module:

- Python cannot put a plug-in object into a wall (AddSymToWall only takes symbols); the SDK's
  AddBreak can. The plugin's 'insert_opening' and 'edit_openings' therefore make the changes
  in C++. The Python commands plan_insert_opening / plan_opening_edit below only read and
  check, and tell the plugin exactly which fields to set.
- A Python run inside a plugin command closes the open undo event, so a command that mixes
  Python changes with C++ wall changes ends up as several undo steps (and Undo can then leave
  a wrong drawing). Planning in Python and changing in C++ keeps each call ONE undo step.
- vs.CreateCustomObject opens the Door/Window Preferences dialog the first time in a drawing,
  which blocks the bridge; the plugin creates the object with the SDK instead.
- Sizes: Door 'DoorWidth'/'DoorHeight', Window 'OverallWidth'/'OverallHeight'. Each has a
  hidden mirror field 'Width'/'Height', and an object in a wall takes its size from the
  mirror, so both are always set together. Field values come back as locale text
  ("2,058e03"), so numbers are also returned as floats.
- A window's height in the wall follows its own 'Elevation' field (at the head by default),
  so `elevation` (bottom of the opening) is written there as bottom + window height.
- Objects inserted in a wall have the wall as parent; FInGroup(wall) does not list them.
- Vectorworks does not redraw an in-wall object whose size is changed in place (ResetObject
  puts the old size back). Resizing replaces it with a copy at the new size in the same wall
  break: all fields except the derived sizes in DERIVED_SIZE, the class and attached records
  are copied. The copy gets a new uuid.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math

import vs

try:
    from .vw_utils import command, get_obj_by_uuid, get_uuid, guard_layer
except ImportError:  # executed as a top-level module inside Vectorworks
    from vw_utils import command, get_obj_by_uuid, get_uuid, guard_layer

T_WALL = 68
T_PLUGIN = 86
MAX_ITEMS = 5000

# kind -> (record name, width field, height field)
KINDS = {
    "door": ("Door", "DoorWidth", "DoorHeight"),
    "window": ("Window", "OverallWidth", "OverallHeight"),
}
REC_TO_KIND = dict((v[0], k) for k, v in KINDS.items())
MIRROR = {"width": "Width", "height": "Height"}
# Sizes derived from the size fields. A copy leaves them for Vectorworks to recalculate;
# copying them would bring the old size back.
DERIVED_SIZE = [
    "ROWidth", "ROHeight", "MOWidth", "MOHeight",
    "RoughOpenWIdth", "RoughOpenHeight", "MasonOpenWIdth", "MasonOpenHeight",
    "RoughOpeningArea", "RoughOpeningPerimater",
]


# --------------------------------------------------------------------------- helpers


def _kind_of(h):
    if not h or vs.GetTypeN(h) != T_PLUGIN:
        return None
    rec = vs.GetParametricRecord(h)
    return REC_TO_KIND.get(vs.GetName(rec)) if rec else None


def _num(text):
    """Parse a Vectorworks field string such as '2,058e03' or '910' into a float."""
    try:
        return float(str(text).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def _fmt(value):
    if isinstance(value, bool):
        return "True" if value else "False"
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return repr(float(value))
    return str(value)


def _fields_known(rec_name):
    rec = vs.GetObject(rec_name)
    if not rec:
        return set()
    return set(vs.GetFldName(rec, i) for i in range(1, int(vs.NumFields(rec)) + 1))


def _check_kind(kind):
    k = str(kind or "").lower()
    if k not in KINDS:
        raise ValueError("kind must be 'door' or 'window'")
    return k


def _wall(uuid):
    h = get_obj_by_uuid(uuid)
    if vs.GetTypeN(h) != T_WALL:
        raise ValueError("object %s is not a straight wall" % uuid)
    return h


def _wall_of(h):
    parent = vs.GetParent(h)
    return parent if parent and vs.GetTypeN(parent) == T_WALL else None


def _size(value, label):
    if value is None:
        return None
    v = float(value)
    if v <= 0:
        raise ValueError("%s must be > 0" % label)
    return v


def _plan_fields(kind, width, height, id_label, fields):
    """Check the changes and return them as an ordered list of [field, text value] plus the
    labels of what changes. Unknown record fields are refused."""
    rec, wf, hf = KINDS[kind]
    known = _fields_known(rec)
    if fields and not isinstance(fields, dict):
        raise ValueError("'fields' must be an object of {field name: value}")
    for k in (fields or {}):
        if known and k not in known:
            raise ValueError("the %s record has no field '%s'" % (rec, k))
    out, changed = [], []
    for field, value, label in ((wf, width, "width"), (hf, height, "height")):
        v = _size(value, label)
        if v is not None:
            out.append([field, _fmt(v)])
            if not known or MIRROR[label] in known:
                out.append([MIRROR[label], _fmt(v)])
            changed.append(label)
    if id_label is not None:
        out.append(["IDLabel", str(id_label)])
        changed.append("id")
    for k, v in (fields or {}).items():
        out.append([k, _fmt(v)])
        changed.append(k)
    return out, changed


def _summary(h, kind, wall, extra):
    rec, wf, hf = KINDS[kind]
    loc = vs.GetSymLoc(h)
    out = {
        "uuid": get_uuid(h),
        "kind": kind,
        "id": vs.GetRField(h, rec, "IDLabel"),
        "width": _num(vs.GetRField(h, rec, wf)),
        "height": _num(vs.GetRField(h, rec, hf)),
        "layer": vs.GetLName(vs.GetLayer(wall if wall else h)),
        "class": vs.GetClass(h),
        "in_wall": bool(wall),
        "wall_uuid": get_uuid(wall) if wall else None,
        "location": [float(loc[0]), float(loc[1])],
        "rotation": float(vs.GetSymRot(h)),
    }
    for f in extra:
        out.setdefault("fields", {})[f] = vs.GetRField(h, rec, f)
    return out


def _collect():
    """All doors/windows, loose or inserted in walls. Returns [(h, kind, wall or None)].

    Objects inside a wall are found by ForEachObject; their parent is the wall (walking the
    wall with FInGroup returns nothing in Vectorworks 2026).
    """
    seen, out = set(), []

    def add(h):
        kind = _kind_of(h)
        if not kind:
            return
        u = get_uuid(h)
        if u in seen:
            return
        seen.add(u)
        out.append((h, kind, _wall_of(h)))

    vs.ForEachObject(add, "((PON='Door') | (PON='Window'))")
    return out


def _edit_args(p):
    uuids = p.get("uuids")
    if isinstance(uuids, str):
        uuids = [uuids]
    if not isinstance(uuids, list) or not uuids:
        raise ValueError("'uuids' must be a non-empty list (from vw_list_openings)")
    width, height, id_label, fields = p.get("width"), p.get("height"), p.get("id_label"), p.get("fields") or {}
    if width is None and height is None and id_label is None and not fields:
        raise ValueError("nothing to change: give width, height, id_label or fields")
    if id_label is not None and len(uuids) > 1:
        raise ValueError("id_label applies to one door/window at a time; pass a single uuid")
    _size(width, "width")
    _size(height, "height")
    targets = []
    for u in uuids:
        h = get_obj_by_uuid(u)
        kind = _kind_of(h)
        if not kind:
            raise ValueError("object %s is not a door or window" % u)
        guard_layer(vs.GetLName(vs.GetLayer(h)))
        targets.append((u, h, kind, _wall_of(h)))
    return targets, width, height, id_label, fields


# --------------------------------------------------------------------------- commands


@command("list_openings", mutating=False)
def cmd_list_openings(p):
    """List doors and windows (also those inside walls) with id, width/height (floats), wall and layer."""
    kind = p.get("kind")
    if kind:
        kind = _check_kind(kind)
    layer = p.get("layer")
    extra = p.get("include_fields") or []
    if not isinstance(extra, list):
        raise ValueError("'include_fields' must be a list of field names")
    items = []
    for h, k, wall in _collect():
        if kind and k != kind:
            continue
        s = _summary(h, k, wall, [f for f in extra if f in _fields_known(KINDS[k][0])])
        if layer and s["layer"] != layer:
            continue
        items.append(s)
    counts = {"door": 0, "window": 0}
    for s in items:
        counts[s["kind"]] += 1
    return {"count": len(items), "counts": counts, "truncated": len(items) > MAX_ITEMS, "openings": items[:MAX_ITEMS]}


def _ensure_definition(rec):
    """The plugin's SDK call opens the Door/Window Preferences dialog (blocking the bridge) when
    the drawing has no Door/Window definition yet. Creating one object without the dialog and
    deleting it again adds the definition. Only happens for the first door/window in a drawing."""
    if not vs.GetObject(rec):
        h = vs.CreateCustomObjectN(rec, (0.0, 0.0), 0.0, False)
        if h:
            vs.DelObject(h)


@command("plan_insert_opening", mutating=False)
def cmd_plan_insert_opening(p):
    """Internal (for the native 'insert_opening'): check an insertion and return the record,
    the point and angle on the wall and the fields to set. Changes nothing in the drawing (the
    first time in a drawing it adds the Door/Window definition; see _ensure_definition)."""
    kind = _check_kind(p.get("kind"))
    wall = _wall(p.get("wall_uuid"))
    guard_layer(vs.GetLName(vs.GetLayer(wall)))
    (x1, y1), (x2, y2) = vs.GetSegPt1(wall), vs.GetSegPt2(wall)
    length = math.hypot(x2 - x1, y2 - y1)
    offset = float(p.get("offset", 0.0))
    if not (0.0 <= offset <= length):
        raise ValueError("offset %.1f is outside the wall (length %.1f, document units)" % (offset, length))
    t = offset / length if length else 0.0
    _ensure_definition(KINDS[kind][0])
    fields, changed = _plan_fields(kind, p.get("width"), p.get("height"), p.get("id_label"), p.get("fields"))
    plan = {
        "kind": kind,
        "record": KINDS[kind][0],
        "point": [x1 + (x2 - x1) * t, y1 + (y2 - y1) * t],
        "angle": math.degrees(math.atan2(y2 - y1, x2 - x1)),
        "wall_length": length,
        "fields": fields,
        "set": changed,
    }
    if kind == "window" and p.get("elevation") is not None:
        # The plugin sets Elevation = bottom + the window's height (head of window); the
        # break height passed to AddBreak is ignored for windows.
        plan["fields"].append(["ElevationSetAt", "Head of Window"])
        plan["window_bottom"] = float(p["elevation"])
        plan["set"].append("elevation")
    if p.get("class_name"):
        plan["class_name"] = str(p["class_name"])
    return plan


@command("plan_opening_edit", mutating=False)
def cmd_plan_opening_edit(p):
    """Internal (for the native 'edit_openings'): check the changes and return, per object,
    the fields to set, and whether it is set in place or replaced by a copy (in-wall resize).
    Changes nothing."""
    targets, width, height, id_label, fields = _edit_args(p)
    resize = width is not None or height is not None
    items = []
    for u, h, kind, wall in targets:
        rec, wf, hf = KINDS[kind]
        planned, changed = _plan_fields(kind, width, height, id_label, fields)
        item = {"uuid": u, "kind": kind, "record": rec, "fields": planned, "changed": changed}
        if resize and wall:
            item["mode"] = "replace"
            item["wall_uuid"] = get_uuid(wall)
            item["skip"] = DERIVED_SIZE
            loc = vs.GetSymLoc(h)
            item["point"] = [float(loc[0]), float(loc[1])]
            item["angle"] = float(vs.GetSymRot(h))
            if kind == "window" and height is not None and \
                    vs.GetRField(h, rec, "ElevationSetAt") == "Head of Window":
                # Keep the bottom of the window where it is: move the head by the height change.
                old_h = _num(vs.GetRField(h, rec, hf)) or 0.0
                head = _num(vs.GetRField(h, rec, "Elevation")) or 0.0
                item["fields"].append(["Elevation", _fmt(head + float(height) - old_h)])
        else:
            item["mode"] = "set"
            if wall:
                item["wall_uuid"] = get_uuid(wall)
        items.append(item)
    return {"items": items}


@command("set_opening_fields")
def cmd_set_opening_fields(p):
    """Change width/height/ID or other fields of doors and windows in place (used when the
    plugin is older than 3.7.0). Resizing doors/windows inside walls is refused."""
    targets, width, height, id_label, fields = _edit_args(p)
    resize = width is not None or height is not None
    for u, h, kind, wall in targets:
        if resize and wall:
            raise ValueError(
                "%s %s is inside a wall: Vectorworks resets the size of a door/window in a wall when it "
                "is changed from a script. Update the Vectorworks MCP plugin to 3.7.0 or newer (it "
                "replaces the object at the new size), resize it in the Object Info palette, or delete "
                "it and insert a new one with vw_insert_opening." % (kind, u)
            )
    out = []
    for u, h, kind, wall in targets:
        planned, changed = _plan_fields(kind, width, height, id_label, fields)
        rec = KINDS[kind][0]
        for f, v in planned:
            vs.SetRField(h, rec, f, v)
        vs.ResetObject(h)
        out.append({"uuid": u, "kind": kind, "changed": changed})
    return {"count": len(out), "openings": out}
