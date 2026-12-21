# Plan: drawing in Vectorworks from the control panel

Status: 2026-12-03. Option B chosen (see "How option B works"). v3.9.0 (spec, checker, preview, apply) is built and live-tested; v3.10.0 (panel and jobs) is not started.

## Goal

A designer opens the control panel, gives it one of these:

- a **prompt** ("meeting room 4800 × 3600, table for 8, credenza on the long wall, dimension it"),
- a **sketch** (photo or scan of a hand sketch),
- an **archive drawing** (PDF, scanned plan or DWG of an existing building),

and Vectorworks draws it as a proper 2D interior drawing:

- with native objects (walls, doors, windows, circles, arcs, rectangles, symbols, hatches, dimensions, text, Spaces), never polylines that imitate them;
- on the studio's layers and classes, with the studio's symbols and styles;
- after the designer has seen a preview and approved it;
- as one undo step;
- with a check afterwards that compares the result with what was asked or supplied.

## What exists today

- The **control panel** (`vectorworks-mcp --ui`, port 8766) has pages for statistics, viewports, publishing sheets, cleaning drawings, audits and a Python console. It has no AI in it; all AI work happens in an MCP client such as Claude.
- The **MCP tools** already include native shapes (circle, arc, rounded rectangle, oval, polyline with arc vertices), walls, doors/windows in walls, Spaces, symbols, dimensions on sheet viewports, text, classes, the library symbol import, and the offline test-fit planner.
- **`draw_batch`** draws many things in one undo step, but only lines, rectangles, circles, arcs, ovals, polylines, text, walls and symbols. Missing for interior work:
  - hatches and tile fills (floor finishes);
  - dimensions on design layers;
  - doors and windows;
  - Spaces;
  - rounded rectangles;
  - wall styles by name;
  - symbol mirroring;
  - casework.
- **The "native shapes only" rule** lives only in the instructions the AI reads. Nothing in the code stops a polyline that imitates a circle.

## The core idea: a drawing spec between interpreting and drawing

```
 prompt / sketch / archive
          │  interpret (AI, or a vector parser for DWG/vector PDF)
          ▼
   drawing spec (JSON of native objects + layer/class + confidence)
          │  check & fix:  native-shape fitter, snapping, studio standards
          ▼
   preview in the panel (SVG over the source image), designer approves / edits
          │  apply: one undo step, native objects only
          ▼
   Vectorworks drawing ──► verify: viewport capture next to the source, list of doubtful items
```

Why a spec in the middle:

- The designer sees and approves **before** anything changes in the drawing.
- The rules are enforced **in code**, not left to the AI. For example:
  - a run of points that lies on a circle becomes a circle;
  - a closed four-sided right-angled shape becomes a rectangle;
  - a pair of parallel lines with a set gap becomes a wall of the matching style;
  - an arc with a line in a wall gap becomes a Door.
- Every input type ends in the same spec, so there is one apply step and one preview to build.
- A spec can be saved, re-run, or used as a template ("standard meeting room").

### Spec contents (first version)

- **Units, scale, origin**, and the target design layer.
- **Elements**, each with a kind, its geometry in document units, class, attributes, and a confidence value plus a note when it was guessed. Kinds:
  - `wall` (style name, thickness, height)
  - `door` / `window` (in a wall, at an offset, with a size)
  - `rect`, `rrect`, `circle`, `arc`, `oval`, `line`
  - `poly` (with arc vertices)
  - `hatch` (boundary plus hatch or tile name)
  - `symbol` (library name, rotation, mirror)
  - `space` (name and number)
  - `text` (style)
  - `dimension` (between two element anchors)
- **Open questions** for the designer, for example "sketch shows no scale: is the long wall 4800?".

## Where the AI runs (the main decision)

| Option | How it works | Good | Not so good |
|---|---|---|---|
| **A. Panel calls Claude directly** (recommended) | The panel gets an "Instruct" page with a prompt box and an upload area. It calls Claude through the Anthropic API with the drawing tools, shows the spec preview, and applies it after approval. The API key is kept in the macOS Keychain. | One window. Works for anyone with the panel. Uploads and preview sit side by side. | Needs an API key and has a cost per drawing. Uploaded archive drawings go to Anthropic, which needs a studio OK. More to build (chat, uploads, keys). |
| **B. Panel prepares, your Claude app draws** | The panel collects files and instructions into a "job" and shows a ready-made prompt to paste into Claude Desktop or Claude Code, which then uses the MCP tools. The panel shows the preview and the verify step. | No API key or extra cost beyond your Claude plan. Less to build. | Two windows and a copy-paste step. Every designer needs Claude set up with the MCP server. |
| **C. No AI, panel forms only** | Forms such as "room W × D, door on wall N at offset X, furniture set: meeting 8". Archive DWG or vector PDF converted by code rules. | Predictable, free, offline. | No sketches and no free prompts; scanned archives can't be read. Far from what you described. |

**How day-to-day work looks after each:**

- **A:** open the panel, type or drop a file, check the preview, click Apply. The drawing appears as one undo step.
- **B:** open the panel, drop files, click "Copy job", paste into Claude, then come back to the panel to approve.
- **C:** fill in a form or pick a template; good for repeated standard rooms only.

A and B can share all the code below the AI (spec, fitter, preview, apply, verify). So B could come first, with A added later.

**Decision (2026-12-03): option B.** A can still be added later on top of the same code.

## How option B works

The panel and the Claude app share a **job**: a folder `~/.vectorworks-mcp/jobs/<job id>/` holding `job.json` (instructions, scale, target layer, status), the uploaded files, the spec, and the designer's feedback. Nothing goes through the clipboard except a short line naming the job.

1. **Panel, "Instruct" page.** The designer types the instruction, drops a sketch, scan, PDF or DWG, sets the target layer and (for sketches) one known size. "Create job" saves the folder and shows a line such as `Draw Vectorworks job 0312-a` with a Copy button.
2. **Claude app.** The designer pastes the line (or types `/vw-job`, a slash command installed with the others, which picks the newest open job). Claude uses new MCP tools:
   - `vw_job_get`: the instructions plus the uploaded images, so Claude can see them;
   - `vw_spec_check`: runs the native-shape fitter and studio rules on a draft spec and returns fixes and errors (for example "elements 4–9 form a circle: use one circle");
   - `vw_spec_submit`: stores the checked spec in the job with status "awaiting approval". Claude does **not** draw yet.
3. **Panel, preview.** The panel sees the new spec, draws the SVG preview over the source image, marks doubtful items, and lets the designer untick elements or leave a comment per element.
4. **Apply.** "Apply" in the panel draws the spec in one undo step (`apply_spec`), then shows a viewport capture next to the source.
5. **Revisions.** "Send back" stores the comments in the job; the designer tells Claude "revise job 0312-a", Claude reads the comments with `vw_job_get` and submits a new spec version. Earlier versions stay in the folder.

Alternatives inside option B, in writing:

| Choice | Recommended | Alternative | Effect on day-to-day work |
|---|---|---|---|
| Where the designer approves | In the panel, with the preview over the source | In the chat: Claude shows `vw_capture_viewport` images and draws after "OK" | Panel: one place to check, untick and comment. Chat: no panel needed, but no side-by-side preview and no per-element untick; the drawing changes before you can judge it fully. |
| How the job reaches Claude | Paste one line or type `/vw-job` | Claude polls for new jobs on its own | Paste: one short step, you stay in control of which chat does the work. Polling: no step, but Claude must already be running and waiting, which Claude Desktop does not do. |
| Who draws | The panel's Apply button | Claude calls `vw_spec_apply` after approval | Panel: the drawing only changes when you click. Claude: one less click, but the drawing can change while you are in another window. Both stay available; the panel is the default. |

Privacy with B: files go to Anthropic through the designer's own Claude app, the same as dropping them into any chat today. Question 4 below becomes a studio rule for Claude use in general, not something this feature adds.

## Input types

1. **Prompt** (easiest, build first). The AI writes the spec straight away. Uses the studio's symbol library: it searches symbols by name and size and asks when nothing fits.
2. **Sketch**. A vision model reads the photo into a spec.
   - Sketches are not to scale, so the panel asks for one known size (a wall length, or two clicks on the image plus a number) before drawing.
   - Everything gets snapped and straightened: right angles, a 50 mm grid, the studio wall thicknesses.
   - Low-confidence elements are shown in a different colour in the preview.
3. **Archive drawing**.
   - **DWG/DXF and vector PDF**: read the vectors with code, not AI. That's more exact. The fitter then turns line pairs into walls, door arcs into Doors and point runs into circles. The AI only labels rooms and picks classes.
   - **Scanned PDF or image**: vision model as for sketches, with scale taken from a dimension or scale bar on the sheet (the designer confirms it).
   - Existing situation goes on the reserved `00 Existing Situation` layer only if the designer says so. Today the tools refuse to write there.

## First version: prompt only (decided 2026-12-03)

Split into two releases so something usable ships early:

**v3.9.0: spec, checker and apply, used from Claude directly (no panel yet).** Built. Not in it: tile fills (no scripting call found; use hatches) and casework.
- The spec format (JSON schema) with the element kinds listed above.
- `vw_spec_check`: validates a spec and runs the native-shape guard. It refuses or fixes:
  - polylines whose points lie on a circle or arc (use `circle` / `arc`);
  - closed right-angled four-sided polylines (use `rect`, or `rrect` with corner arcs);
  - runs of short lines that should be one line or one polyline;
  - unknown classes, layers, symbols or wall styles (with the nearest names).
- `vw_spec_apply`: draws a checked spec in one undo step. It adds what `draw_batch` lacks today: hatches, design-layer dimensions, doors/windows in the spec's walls, Spaces, rounded rectangles, wall styles by name and mirrored symbols.
- `vw_spec_preview`: an SVG of the spec, so Claude (and later the panel) can show it before drawing.
- Server instructions changed so Claude drafts a spec, checks it and asks before applying.

**v3.10.0: the panel's Instruct page and jobs.**
- Job folder, `vw_job_get`, `vw_spec_submit`, `/vw-job`.
- Instruct page with prompt box, preview, untick/comment per element, Apply and Send back.
- The verify view (capture next to the source).

Alternatives, in writing:

| Choice | Recommended | Alternative | Effect on day-to-day work |
|---|---|---|---|
| Release split | Two releases (3.9.0 tools, 3.10.0 panel) | One release with everything | Split: you can draw from a prompt in Claude within the first release and the panel builds on tested tools. One release: you see the whole flow at once, but later and with more to test in one go. |
| New tool or extend `draw_batch` | New `vw_spec_*` tools; `draw_batch` stays as it is | Add the new kinds to `draw_batch` | New tools: existing scripts and prompts keep working; the guard only applies to specs. Extending: one drawing tool instead of two, but the guard would change how `draw_batch` behaves for everything that uses it today. |
| Guard behaviour | Refuse with a fix suggestion | Silently convert (e.g. polyline → circle) | Refuse: Claude sees and corrects the mistake, nothing unexpected lands in the drawing. Convert: fewer round trips, but the drawing can differ from what Claude reported. |

Still needed before symbols and studio styles work well: where the D/DOCK template and the furniture symbol library live (question 3). v3.9.0 can start without them, using whatever is in the open drawing.

## Work needed (rough order)

1. **Spec and checker**: the JSON format, the native-shape fitter (circle, arc and rectangle fitting, snapping, wall-pair detection) and a standards mapper (D/DOCK layers and NL-SfB classes, wall styles, hatches, text and dimension styles). Unit tests against example specs.
2. **Wider batch drawing**: add hatches/tiles, design-layer dimensions, doors and windows, Spaces, rounded rectangles, wall styles, and symbol mirroring to `draw_batch` (or a new `apply_spec`), all in one undo step. Add a **guard** that refuses polylines which are really circles, arcs or rectangles.
3. **Panel "Instruct" page**: a prompt box, uploads, an SVG preview over the source with per-element accept/reject, Apply, and a verify view (viewport capture next to the source).
4. **AI connection (option B)**: the job folder, `vw_job_get`, `vw_spec_check`, `vw_spec_submit`, the `/vw-job` slash command, and the panel's revision loop.
5. **Sketch input**: scale calibration and doubtful-item highlighting.
6. **Archive input**: DWG/vector PDF tracing to native objects, then scans.
7. **Iterating**: "move the sofa 300 to the left", "swap to the round table", working on the selection and existing objects.

Stages 1–3 are needed whatever is chosen; prompt-only drawing works after stage 4.

## Risks

- **Sizes from sketches are guesses.** Always ask for a scale, and show which elements are doubtful.
- **Symbols that don't exist.** The AI must pick from the real library, or ask. It must never draw furniture out of lines.
- **Privacy.** Archive drawings of client buildings sent to an AI service need a studio decision (option A especially).
- **Cost** per drawing with option A: needs measuring on real examples before choosing.
- **Busy or stuck Vectorworks** during long applies. Keep the existing one-undo-step and busy checks, and apply in one batch.
- **Scope creep** into sections and elevations. Keep version 1 to 2D plans.

## Questions for you

1. ~~Where should the AI run?~~ Decided: B.
2. ~~Which input first?~~ Decided: prompt.
3. Which standards and libraries are the reference? The D/DOCK template for classes, wall styles, hatches and text/dimension styles, and the furniture symbol library: where are they?
4. Is sending client archive drawings to Claude allowed under the studio's rules?
5. Two or three real examples (one prompt, one sketch, one archive plan) to test against.
