# Figma Output Format Reference

The CLI outputs design data as YAML (default) or JSON (`--json`). The structure has three top-level sections.

## Schema

```yaml
metadata:
  name: "File or page name"
  components: { ... }
  componentSets: { ... }

nodes:
  - id: "0:1"
    name: "Page 1"
    type: CANVAS
    children:
      - id: "1:2"
        name: "Header"
        type: FRAME
        layout: layout_ABC123      # reference to globalVars.styles
        fills: fill_DEF456
        children: [...]

globalVars:
  styles:
    layout_ABC123:
      mode: row
      justifyContent: center
      gap: 16px
      padding: 24px
    fill_DEF456:
      - "#1A1A2E"
    style_GHI789:
      fontFamily: Inter
      fontWeight: 600
      fontSize: 16
      lineHeight: 1.5em
```

## Top-Level Sections

### metadata

| Field | Type | Description |
|---|---|---|
| name | string | File or page name from Figma |
| components | object | Map of component ID to simplified component info (id, key, name, componentSetId) |
| componentSets | object | Map of component set ID to info (id, key, name, description) |

### nodes

Recursive tree of design nodes. Each node has:

| Field | Type | Description |
|---|---|---|
| id | string | Figma node ID (e.g., "1:234") |
| name | string | Layer name in Figma |
| type | string | Node type (FRAME, TEXT, RECTANGLE, IMAGE-SVG, INSTANCE, etc.) |
| layout | string/null | Reference to a layout style in globalVars |
| fills | string/null | Reference to a fill style in globalVars |
| strokes | string/null | Reference to a stroke style in globalVars |
| effects | string/null | Reference to an effects style in globalVars |
| text | string/null | Text content (TEXT nodes only) |
| textStyle | string/null | Reference to a text style in globalVars |
| opacity | number/null | Opacity if not 1.0 |
| borderRadius | string/null | CSS border-radius value |
| componentId | string/null | Component ID (INSTANCE nodes only) |
| componentProperties | list/null | Component property overrides (INSTANCE nodes) |
| children | list/null | Child nodes (recursive) |

### globalVars

Contains deduplicated styles referenced by nodes via variable IDs.

#### Layout styles

```yaml
layout_ABC123:
  mode: row | column | none
  justifyContent: flex-end | center | space-between
  alignItems: flex-end | center | stretch | baseline
  wrap: true
  gap: 16px
  padding: 24px 16px
  overflowScroll: [x, y]
  sizing:
    horizontal: fixed | fill | hug
    vertical: fixed | fill | hug
  width: 320
  height: 48
  position: absolute
  locationRelativeToParent: { x: 10, y: 20 }
```

#### Fill styles

Fills are arrays (top-to-bottom paint order):

```yaml
fill_DEF456:
  - "#FF5733"                           # solid hex
  - "rgba(255, 87, 51, 0.5)"           # solid with opacity
  - type: IMAGE                          # image fill
    imageRef: "abc123"
    scaleMode: FILL
    objectFit: cover
    imageDownloadArguments: { ... }
  - type: GRADIENT_LINEAR                # gradient fill
    gradient: "linear-gradient(90deg, rgba(0,0,0,1) 0%, rgba(255,255,255,1) 100%)"
```

#### Text styles

```yaml
style_GHI789:
  fontFamily: Inter
  fontWeight: 600
  fontSize: 16
  lineHeight: 1.5em
  letterSpacing: 2%
  textCase: UPPER
  textAlignHorizontal: CENTER
  textAlignVertical: TOP
```

#### Stroke styles

```yaml
stroke_JKL012:
  colors:
    - "#E0E0E0"
  strokeWeight: 1px
  strokeDashes: [5, 3]
```

#### Effect styles

```yaml
effect_MNO345:
  boxShadow: "0px 4px 8px 0px rgba(0, 0, 0, 0.1)"
  filter: "blur(4px)"
  backdropFilter: "blur(10px)"
  textShadow: "1px 1px 2px rgba(0, 0, 0, 0.5)"
```

## Node Types

| Type | Description |
|---|---|
| CANVAS | Page in Figma file |
| FRAME | Container / auto-layout frame |
| GROUP | Group of layers |
| TEXT | Text layer |
| RECTANGLE | Rectangle shape |
| ELLIPSE | Ellipse/circle shape |
| LINE | Line shape |
| STAR | Star shape |
| REGULAR_POLYGON | Polygon shape |
| IMAGE-SVG | Vector/SVG node (or collapsed SVG container) |
| INSTANCE | Component instance |
| COMPONENT | Component definition |
| COMPONENT_SET | Variant set |

## SVG Collapsing

FRAME, GROUP, or INSTANCE nodes where all children are SVG-eligible types (IMAGE-SVG, STAR, LINE, ELLIPSE, REGULAR_POLYGON, RECTANGLE) are collapsed to a single `IMAGE-SVG` node with no children. This simplifies icon/illustration containers.
