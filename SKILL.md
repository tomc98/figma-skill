---
name: figma
description: Fetch Figma design data and download images. Use when user shares a Figma URL, asks about a design file, wants to implement a design, or needs assets from Figma.
allowed-tools: Bash, Read, Write
---

# Figma Design Integration

Cache-first access to Figma files: fetch once, browse locally, screenshot any node, pull simplified YAML on demand. No repeated API hits.

---

## When to Use

- User shares a Figma URL (figma.com/file/... or figma.com/design/...)
- User asks to "implement this design" or "get the design data"
- User wants to download assets/images from Figma
- User references a Figma file key or node ID

## The Workflow (always follow this order)

1. **`fetch`** the file once — grabs the full `/files/:key` response (can be 100MB+), builds indexes, caches everything under `~/.claude/skills/figma/cache/<file_key>/`. One API call.
2. **`pages`** to see all canvases with frame counts, then **`frames`** / **`outline`** to drill into one page — pure local reads, no API.
3. **`sheet`** a section or page to see EVERY frame at once as one labeled contact-sheet PNG, then Read it. Best first visual. One API call (batched).
4. **`reveal`** a specific frame to get path + screenshot + outline + text in one go. One API call (cached after).
5. **`node`** for the simplified YAML of that specific frame. Size-gated at 500KB by default.
6. **`text`**, **`search`** for content-level questions.
7. **`export`** when you need a complete bundle (screenshot + YAML + assets + README) for code generation.
8. **`tokens`**, **`usage`** for design-system audits (colors, typography, component adoption).
9. **`download-images`** for ad-hoc asset export.

Do NOT default to dumping the whole file or an entire page — the output can be millions of lines. Zoom in.

## URL Parsing

Every command accepts either a file key or a full Figma URL. If the URL contains `?node-id=...`, it's used as the default target (normalized from `1-2` to `1:2`).

## Commands

All commands use: `uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py`

### `fetch FILE_KEY_OR_URL [--force]`
One-shot cache population. Idempotent — re-runs are instant unless `--force`.
```bash
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py fetch "https://www.figma.com/design/KEY/name?node-id=1-2"
```

### `status FILE_KEY_OR_URL`
Cache summary: file name, fetch time, total nodes, node-type histogram, pages, components. No API.

### `pages FILE_KEY_OR_URL [--empty] [--sheet] [--cols 4] [--json]`
List every canvas (page) with id, name, and frame count. Non-empty pages by default; `--empty` includes spacer pages. `--sheet` renders a contact-sheet PNG showing one preview per page (heavy — 1 API render per page). **First-call orientation**.

### `frames FILE_KEY_OR_URL [--json]`
Top-level frames grouped by page. Use after you've picked a page via `pages`. No API.

### `outline FILE_KEY_OR_URL [--node-id ID] [--max-depth N] [--limit N]`
Indented tree of navigable nodes (CANVAS/SECTION/FRAME/COMPONENT/INSTANCE/GROUP). Greppable. Default `--limit 200`; pass `--limit 0` for unlimited. No API.

### `search FILE_KEY_OR_URL QUERY [--names-only] [--type T1,T2] [--limit N] [--json]`
Substring search across node names AND text content. `--type CANVAS` finds pages only; `--type FRAME,COMPONENT` narrows results. Returns `id, type, source, value`. No API.

### `variables FILE_KEY_OR_URL [--json]`
Emit cached design tokens (`/files/:key/variables/local`). Requires Figma plan with `file_variables:read` scope; silently absent otherwise.

### `sheet FILE_KEY_OR_URL --node-id PARENT_ID [--cols 3] [--max 24] [--scale 1] [--types FRAME,SECTION] [--title "..."]`
Render all direct children of a parent node as a single labeled contact-sheet PNG. One batched API call for all frames, then Pillow tiles them into a grid with name + id + type labels. **Read the PNG** to see every screen on a page at once. Ideal first visual step when exploring a new page.
```bash
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py sheet "URL" --node-id 6853:15739 --cols 3 --max 12
```

### `reveal FILE_KEY_OR_URL --node-id ID [--scale 2] [--outline-depth 2] [--outline-limit 40] [--text-limit 30]`
One-stop node inspection — prints name/type/id header, ancestry path, bounding-box size, screenshot path (renders if not cached), outline of subtree, and all text content inside. Preferred over separate screenshot + outline + node calls.
```bash
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py reveal "URL" --node-id 6831:4049
```

### `text FILE_KEY_OR_URL [--node-id ID] [--unique] [--json]`
Extract all TEXT-node content. Scope to a subtree with `--node-id`, or omit for the entire file. Great for copy audits and "what does this screen say". No API.

### `screenshot FILE_KEY_OR_URL --node-id ID [--scale 2] [--format png|svg] [--force]`
Render a node via `/images`, cache the PNG, print the file path. **After running, Read the PNG so you can see the design.** Cached — second call is free.
```bash
# 1) get path
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py screenshot "URL" --node-id 6831:4049
# 2) Read the printed path (multimodal view)
```

### `node FILE_KEY_OR_URL --node-id ID [--depth N] [--save PATH] [--with-components] [--max-bytes N] [--force] [--json]`
Simplified YAML for a single node, extracted from the **cached raw file** (no API). Includes an ancestry breadcrumb in `path`.

**Size guard**: aborts if output > 500KB, prints the top-level children of the node so you can drill down. Override with `--force` or redirect via `--save`.

```bash
# Ideal path: specific frame with full detail
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py node "URL" --node-id 6831:4049

# Too big? Cap depth
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py node "URL" --node-id 6853:15298 --depth 3

# Or save to disk to bypass context
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py node "URL" --node-id 6853:15298 --save /tmp/node.yaml
```

### `export FILE_KEY_OR_URL --node-id ID [--out DIR] [--depth N] [--scale 2]`
**Bundle a frame into a code-gen-ready directory**: screenshot, simplified `data.yaml`, `text.txt`, auto-discovered image assets, and a `README.md` tying it all together. Defaults to `<cache>/exports/<nodeId>/`. Hand this directory to a code generator or developer as a complete "implement this" package.

```bash
uv run --with pyyaml,Pillow ~/.claude/skills/figma/scripts/figma.py export "URL" --node-id 6844:3009 --out ./designs/ai-thinking
# → ./designs/ai-thinking/
#     README.md, screenshot.png, data.yaml, text.txt, assets/avatar-xxxx.png
```

### `tokens FILE_KEY_OR_URL [--min-usage N] [--limit N] [--format text|yaml] [--json]`
**Design-system audit**: extract unique colors (SOLID fills + strokes) and typography (fontFamily/weight/size/lineHeight) across the cached file, sorted by usage count. Shows an example node for each style. No API.

### `usage FILE_KEY_OR_URL [--min-usage N] [--name-contains STR] [--limit N] [--json]`
**Component usage counts**: how many times each `componentId` is instantiated across the file. Tells you which components matter most. No API.

### `download-images FILE_KEY_OR_URL --nodes '[...]' --local-path DIR [--png-scale 2]`
Batch-download image assets. `--nodes` is a JSON array of `{nodeId, imageRef?, fileName}` — `imageRef` uses cached `/files/:key/images` URLs (for IMAGE fills); `nodeId` without `imageRef` renders the node.

### `get-data FILE_KEY_OR_URL [--node-id ID] [--depth N] [--json]` (legacy)
Back-compat wrapper: fetches if needed, then runs `node`. Prefer the new workflow.

## Output Format (for `node` command)

```yaml
metadata:
  name: "File name"
path:
  - DOCUMENT:0:0 Document
  - CANVAS:123:1 Page name
  - FRAME:456:7 Screen name     # ancestry breadcrumb
nodes:
  - id: "456:7"
    name: "Screen"
    type: FRAME
    layout: layout_ABC123          # reference into globalVars.styles
    fills: fill_DEF456
    children: [...]
globalVars:
  styles:
    layout_ABC123: {mode: row, justifyContent: center, gap: 16px, padding: 24px}
    fill_DEF456:  ["#1A1A2E"]
    style_GHI789: {fontFamily: Inter, fontWeight: 600, fontSize: 16, lineHeight: 1.5em}
```

`globalVars` style IDs are deterministic content hashes — same input always produces the same ID.

See `references/output-format.md` for full schema (layout, fills, strokes, effects, text, gradients, images).

## CSS Mapping Cheat-Sheet

| Figma | CSS |
|---|---|
| `layoutMode: HORIZONTAL/VERTICAL` | `flex-direction: row / column` |
| `primaryAxisAlignItems` | `justify-content` |
| `counterAxisAlignItems` | `align-items` |
| `fills: SOLID` | `background-color` |
| `fills: IMAGE` | `background-image` / `object-fit` |
| `fills: GRADIENT_*` | `linear/radial/conic-gradient()` |
| `effects: DROP_SHADOW` | `box-shadow` |
| `effects: LAYER_BLUR` | `filter: blur()` |
| `effects: BACKGROUND_BLUR` | `backdrop-filter: blur()` |

## Cache Layout

```
~/.claude/skills/figma/cache/<file_key>/
  raw/
    file.json          authoritative cached /files response
    image-fills.json   imageRef → CDN URL map
    variables.json     design tokens (if available)
    meta.json          fetch timestamp, file version
  index/
    outline.txt        indented navigable-node tree
    frames.yaml        pages → top-level frames
    text.txt           id \t text content for all TEXT nodes
    components.yaml    component + componentSet dictionary
    stats.yaml         counts, sizes
  screenshots/         lazily-rendered PNGs
  sheets/              lazily-generated contact-sheet PNGs
  exports/<node_id>/   lazily-built export bundles (screenshot + yaml + assets + README)
```

Cache persists across sessions. Re-run `fetch --force` when the Figma file has changed.

## Setup

Set your Figma API token in `~/.claude/settings.json`:

```json
{
  "env": {
    "FIGMA_API_KEY": "your-figma-personal-access-token"
  }
}
```

Or OAuth: `FIGMA_OAUTH_TOKEN`. Token must include scopes for file content and images. For `variables` add `file_variables:read`.

Generate a token at: https://www.figma.com/developers/api#access-tokens

## Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| 403 on fetch | Token lacks file-read scope | Regenerate with full read scopes |
| 403 on variables only | Token lacks `file_variables:read` | Optional — variables are best-effort |
| 404 Not Found | Invalid file key or node ID | Check URL; CLI auto-converts `-` to `:` |
| 429 Rate Limited (long cooldown) | Too many `/images` render calls | The image-render endpoint has tight quotas. Screenshots and sheets both hit it. Favor cache reuse, avoid `pages --sheet` / big `sheet --max` until the quota resets. The structured `/files` cache is unaffected. |
| Output too big | Node has too many descendants | Reduce `--depth`, pick a deeper node, or `--save` to file |
| YAML/Pillow import error | Missing deps | Use `uv run --with pyyaml,Pillow` prefix |

## API-cost cheat sheet

| Command | Cost | When to use |
|---|---|---|
| `fetch` | 1 heavy /files call (one-time) | Once per file, or after Figma edits |
| `screenshot` | 1 /images call (cached after) | When you need to see one frame |
| `sheet` | 1 batched /images call for N children | When exploring a page's screens |
| `pages --sheet` | 1 batched /images call, 1 render per page | Whole-file tour — reserve for first orientation |
| `export` | 0–2 (screenshot + assets, mostly cached) | Bundling a frame for implementation |
| Everything else | 0 (local cache reads) | Free — use liberally |

## Self-Healing

When a command fails unexpectedly:

1. **Diagnose** — read the error and the API response
2. **Propose** — describe the fix to the user
3. **Await approval** — do not edit scripts without confirmation
4. **Apply** — minimal change
5. **Verify** — re-run the failed command
