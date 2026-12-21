# Plan: Model Health page in the control panel

Status: 2026-12-03. Proposal only, nothing built. It needs the decisions at the end before any work starts.

## Goal

A new **Model Health** page in the control panel (`vectorworks-mcp --ui`). One button runs a read-only inspection of the open drawing and returns:

- a **score per category** (spatial, geometry, relations, clearances, data, file size), each with a traffic light;
- a **list of findings**. Each finding has a severity, a short reason, the objects involved (uuid, layer, class) and, where it is safe, a fix;
- **Select in Vectorworks** and **Zoom to** buttons on each finding, so the designer can look at it;
- **data completeness tables** for the schedules the studio delivers (rooms, FF&E, walls, doors, lighting, joinery, materials), showing which fields are filled and which are empty;
- an **export** of the report (HTML/PDF/BCF-like JSON), and a snapshot, so the next run can show what got better or worse (the Statistics page already keeps snapshots like this).

Nothing changes the drawing unless the designer presses a fix button. Each fix is one undo step, with a dry run first, like the Clean Drawing page.

## What exists today that this builds on

- **Statistics page:** `vw_drawing_stats`, `stats.py` (9 categories, provenance, snapshots, deltas).
- **Audits & Console page:** class and style audits, text census, colour scan, dimension style diff, viewport list.
- **Clean Drawing page:** NL-SfB class checks with a dry run and then a fix.
- **Read tools:** `vw_inventory`, `vw_layer_census`, `vw_class_usage`, `vw_list_openings`, `vw_list_spaces`, `vw_furniture_inventory`, `vw_list_records`, `vw_count_symbols`.
- **Export tools:** `vw_export_ifc` (works after the drawing has been exported to IFC once by hand).

About a third of the proposed checks reuse these directly.

## The key design question: inspect Vectorworks, or inspect the IFC?

The two lists you sent are written in IFC terms (`IfcSpace`, `IfcRelVoidsElement`, `Pset_*Common`, `GlobalId`, `IfcMappedItem`). There are two ways to check them:

| | A. Native: inspect the open Vectorworks drawing | B. IFC: export IFC, then inspect the file |
|---|---|---|
| How | Python in Vectorworks (new `vw_runtime/cmd_health.py`) reads objects, walls, symbols, Spaces, records and IFC data attached to objects | `vw_export_ifc` writes a file, then the MCP server parses it with IfcOpenShell |
| Speed | Seconds, live, can select and zoom to objects | Export takes 10 s to minutes; parsing is fast |
| Strong at | Layers/classes, symbols vs. unique geometry, duplicates, walls and openings, Spaces, records, file bloat, clearances in plan | Exactly what the client or contractor will receive: GUIDs, Psets, proxy share, containment, mapped items |
| Weak at | IFC-only facts (GUID uniqueness after export, what becomes a proxy) are predicted, not measured | Can't select objects in Vectorworks directly (needs an IFC GUID to uuid lookup); needs a new dependency (IfcOpenShell, LGPL, ~40 MB wheel); IFC export first needs a manual export once per drawing |

**Recommendation: A first, then B as an optional "Check the IFC" button.** Most of the value for an interior studio is in the native checks: the designer can fix things in place. The IFC check is then for the hand-off moment.

**Alternatives:**
- **B only.** One truth: the delivered file. But the designer can't click a finding and see it in Vectorworks, and every run needs an export.
- **An external checker** (Solibri, BIMcollab Zoom, the buildingSMART IDS validator) for the IFC side, with only the native checks built here. This is less code and a proven tool, but it needs another licence or app and gives no panel integration.

## The checks, one by one

Legend:
- **Built from:** *reuse* = an existing tool does most of it; *native* = new Vectorworks-side code; *IFC* = needs option B.
- **Confidence:**
  - *sure*: Vectorworks gives the answer directly.
  - *spike*: needs a short live test first, because the scripting call is unproven.
  - *partial*: only part of the check is possible.

### 1. Spatial and geolocation

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Objects far from the internal origin (default > 1 km) | native | sure | bounding boxes per layer; also the user origin vs. internal origin offset |
| Georeference set / missing | native | spike | document georeferencing settings |
| Objects outside any story / on a layer with no story | native | sure | design layer ↔ story mapping |
| Object on the wrong level (Z far from its layer's elevation) | native | partial | 3D objects only; 2D plan objects have no Z |
| Spaces with open or self-intersecting outlines | native | sure | Space boundary polygon test |
| Overlapping Spaces (double-counted area) | native | sure | polygon intersection in Python (pure geometry, no dependency) |
| Space outside the wall envelope | native | partial | needs the envelope; use the outer wall faces when present |
| Unit mismatch (e.g. mm drawn as m) | native | sure | typical object sizes vs. units: a 1600 desk drawn as 1.6 mm is flagged |
| Non-uniformly scaled symbols | native | sure | symbol X/Y/Z scale factors |

### 2. Geometry and mesh hygiene

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Very short walls / lines (< 5 mm) and slivers | native | sure | |
| Zero-length / zero-area / zero-volume objects | native | sure | |
| Exact duplicates on the same spot | native | sure | same type, class, bbox and geometry hash; the Clean Drawing page can offer the delete |
| Coplanar overlapping objects (z-fighting) | native | partial | 2D: identical outlines; 3D: same bbox, different object |
| High-poly symbols (vendor FF&E) | native | spike | mesh face counts inside symbol definitions; the definition is counted once and shown with its instance count |
| Non-manifold / open meshes, flipped normals | native | spike | Vectorworks solids are Parasolid and almost always closed; imported meshes are the risk. Possibly only "mesh is open: yes/no" |

### 3. Topology and relations

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Doors/windows not in a wall | reuse (`vw_list_openings`) | sure | |
| Walls that don't join (gaps < 50 mm at ends) | native | sure | the office test fit showed this: walls on two layers can't join |
| Walls of one plan split over several layers | native | sure | |
| Lighting/track runs not connected | native | partial | lighting devices and tracks; no MEP system model in an interior file |
| Loose parts that should be one symbol/group (e.g. a desk cluster drawn as 30 rectangles) | native | partial | heuristic, shown as a "suggestion", never an error |

### 4. Clashes and clearances (interior-specific, high value)

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Door swing hits furniture | native | sure | swing arc polygon vs. furniture outlines in plan |
| Accessible WC: 1500 turning circle free | native | sure | needs the room to be known (a Space, or a WC symbol inside walls) |
| Free path widths (e.g. ≥ 900 / 1200 mm) between furniture | native | partial | a grid sweep over open floor; slower, can run on demand |
| Furniture overlapping walls or other furniture | native | sure | |
| Walls through columns / structure without joins | native | sure | |
| Objects above/below the floor (Z offset ≠ 0) | native | partial | 3D objects and hybrid symbols only |
| Ceiling lights clashing with grid / ducts | native | spike | needs a ceiling model; most D/DOCK files don't have one |

### 5. Data, naming and classification

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Classes and layers following NL-SfB naming (regex per studio) | reuse (Clean Drawing, `vw_standards`) | sure | rules from a studio file, so other firms can change them |
| Objects in class "None" / unclassified | reuse | sure | |
| Missing records / empty fields / placeholders ("Type 1", "Generic", "TBD") | native | sure | per schedule type, see below |
| Duplicate marks (door IDs, joinery marks, FF&E tags) | native | sure | |
| Share of objects that will export as `IfcBuildingElementProxy` | native (prediction) + IFC (measured) | partial | from each object's IFC mapping in Vectorworks |
| Pset completeness (FireRating, AcousticRating, IsExternal...) | native (IFC data on objects) or IFC | spike | |
| Duplicate / malformed GlobalIds | IFC | sure (in B) | |

### 6. File size and performance

| Check | Built from | Confidence | Notes |
|---|---|---|---|
| Unused symbols, hatches, textures, materials, styles | native | sure | the resource list with use counts |
| Near-duplicate resources (`Oak_Veneer`, `Oak_Veneer (1)`, `Oak_Veneer_Copy`) | native | sure | name normalisation |
| Large embedded images / textures | native | spike | image resource pixel sizes |
| Unique geometry vs. symbol instances (200 chairs as 200 groups) | native | sure | geometry hash of groups; suggests converting to a symbol |
| Object counts per layer, heaviest layers | reuse (`vw_layer_census`) | sure | |

### 7. Data completeness per schedule (your second list)

A table per schedule: rows = objects, columns = required fields, cells green/empty/placeholder. The required fields come from a **studio profile** (a JSON or YAML file), not from code, so the studio can change them per project or per client (the IDS idea, without an IDS editor).

| Schedule | Objects | Example required fields |
|---|---|---|
| Rooms | Spaces | number, name, zone, storey, net area, ceiling height, floor/wall/ceiling finish, occupancy |
| FF&E | furniture symbols / objects | mark, NL-SfB code, item, manufacturer, product code, finish, W×D×H, status (existing/reuse/new), unit cost, lead time |
| Walls | walls | type mark, fire rating, Rw, load-bearing, length, height, net side area |
| Doors & glazing | doors/windows | mark, leaf W×H, clear width, operation, from/to room, fire rating, hardware set |
| Lighting / RCP | lighting devices | type mark, mounting, wattage, lumen, CCT, CRI, control zone |
| Joinery | joinery symbols/classes | J-mark, sheet reference, carcass, finish code, worktop |
| Materials / circularity | materials, components | material name, mass/volume, kgCO2e/kg, recycled %, EPD reference |

Quantities that Vectorworks can compute (areas, lengths, volumes, from/to rooms, clear widths) are **calculated by the check**, not required as typed fields. Missing quantities or zero values are flagged as "zero-quantity" errors.

## How the page works

1. **Run check.** The panel calls a new `health_check` command, wrapped as read-only. It returns all findings in one go, in the order of the categories. If a profile is set, the completeness tables are included. Expected time is 1–10 s for a typical D/DOCK file. Heavy checks (path widths, high-poly symbols) are behind a "deep check" toggle.
2. **Score.** Each category gets a score. Errors count most, warnings less and suggestions not at all. The score is relative to the object count, so big files aren't punished for being big.
3. **Findings list.** You can filter by category, severity, layer and class. Each finding has **Select**, **Zoom to** and, where available, **Fix (dry run)** buttons. The fixes come from existing tools:
   - delete duplicates;
   - purge unused resources;
   - reclass to NL-SfB;
   - join walls;
   - convert identical groups to a symbol.
4. **Snapshot and compare.** Each run is saved like a statistics snapshot. The page shows "12 fewer errors than yesterday".
5. **Report.** A single HTML/PDF file for the BIM coordinator or client, plus JSON for other tools.
6. **MCP tool.** The same check is available as `vw_health_check`, so Claude can run it, explain the findings and fix them with the designer.

## Phases

| Version | Scope | Size |
|---|---|---|
| 3.10.x (after the drawing-assistant work, or before it, your call) | Native checks marked *sure* in sections 1–3, 5 and 6, plus the page, findings list, select/zoom, snapshots | medium: one new runtime module, one page, ~40 tests |
| next | Section 4 clearances (door swings, turning circles, overlaps) and the studio profile with completeness tables (section 7) | medium |
| next | *spike* items (meshes, georeference, Psets, images) after a short live test each | small–medium |
| optional | Option B: export IFC + IfcOpenShell check, GUIDs, proxy share, mapped items, IDS file import | medium, plus a new dependency |

## Decisions (2026-12-03, made by Claude at the user's request)

1. **Native first (A); IFC check (B) later as an optional button.**
   - *Why:* designers fix problems in Vectorworks, so a finding has to be clickable. There is also no new dependency, and no manual IFC export is needed first.
   - *Alternatives:* IFC only, which checks exactly what is delivered but has no click-to-object and needs an export per run. Or an external checker (Solibri, BIMcollab), which is proven but needs another app or licence and gives no panel integration.
2. **Required fields live in a studio profile file:** `~/.vectorworks-mcp/health-profile.json`. A D/DOCK default (NL-SfB) ships with the tool, and a copy can sit next to a project to override it.
   - *Why:* fields differ per project and client, and the studio can change them without a release.
   - *Alternative:* rules built into the code, which are simpler but need a new release for every change.
3. **Health page before v3.10.0 (the Instruct page).**
   - *Why:* it is read-only, so it is low risk, useful at once for every project, and it reuses existing tools. Its checks (overlaps, door swings, walls that don't join) also become the "check afterwards" step that the drawing assistant needs.
   - *Alternative:* the Instruct page first, if drawing from the panel matters more to the team right now.
4. **Read-only first, fix buttons in the next version.** The first version has Select, Zoom to, snapshots and the report. Fixes come next, each with a dry run and one undo step, reusing the Clean Drawing and purge tools.
   - *Why:* get the findings right before anything edits drawings.
   - *Alternative:* include fixes from the start, which is quicker to value but more to test at once.

Resulting order:
- **v3.10.0:** Health page, read-only. Native *sure* checks from sections 1, 2, 3, 5 and 6, the studio profile, and the completeness tables (section 7).
- **v3.11.0:** clearances (section 4) and fix buttons.
- **v3.12.0:** the Instruct page (the previous v3.10.0 plan).
- **Later:** the *spike* items and the IFC check.
