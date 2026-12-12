# ADR-0018: Interface components on native HTML elements

- **Status:** Accepted — approved by the owner on 2026-12-12 (proposed in Milestone 7). Amends the
  "Styling and components" row of [ADR-0004](0004-web-frontend-stack.md).
- **Date:** 2026-12-12

## Context

ADR-0004 chose shadcn/ui components copied into the repository, on Radix UI or Base UI primitives,
with the primitive library to be chosen in Milestone 7. Building the Milestone 7 screens showed
which interactive parts the product actually needs:

| Need | What it takes |
|---|---|
| Dialog (new project) | Modal, focus moved inside and returned, Escape closes, background inert |
| Selects (workspace, filters, graph level and layout, depth) | Plain single choice from a short list |
| File tree | The WAI-ARIA tree pattern: roving focus, arrow keys, Home and End, lazy folders |
| Tabs between analysis views | Links between routes, with `aria-current` |
| Buttons, fields, badges, cards, notices, progress | Styling only |

None of those needs a menu, combobox, popover, tooltip or other widget that browsers lack, which is
where a primitive library earns its weight. The browser's `<dialog>` with `showModal()` already
provides the modal behavior (inert background, Escape, top layer), and native `<select>` is the
most accessible single choice on every platform, including mobile. Neither Radix nor Base UI
offers a tree, so that one is ours either way.

## Options considered

1. **Native elements plus small components of our own** (proposed): `<dialog>`, `<select>`,
   `<input type="file">`, `<progress>` semantics, a custom ARIA tree; Tailwind for styling.
2. **shadcn/ui on Radix UI**, as ADR-0004 expected: mature, but adds a dependency per primitive and
   copied component code, for widgets that native elements already cover here.
3. **shadcn/ui on Base UI**: the same trade-off, with a younger library.

## Decision

Build the interface on native HTML elements, with a handful of components of our own in
`apps/web/src/components/ui` (button, field, select field, dialog, card, badge, states, progress).
The tree follows the WAI-ARIA tree pattern. A primitive library is reconsidered when the product
needs a widget that has no native equivalent (for example a command palette or combobox).

## Consequences

- No component-library dependencies; the whole design system is about 470 lines we read and test.
- Native controls look slightly different on each platform; they are styled to match where
  browsers allow, and they keep platform behavior (mobile pickers, screen-reader support).
- We own the tree's keyboard behavior, so it has its own component test, and the E2E journey
  drives it with the keyboard.
- The `<dialog>` element must be opened with `showModal()` to be modal; the component does this
  and moves focus to the first field (React's `autoFocus` runs while the dialog is still hidden).

## Verification

- Component tests: the tree's keyboard model (arrow keys, Home and End, expand and collapse, one
  tab stop), the error and permission states, the meter list.
- E2E (`journey.spec.ts`): the dialog takes focus on its first field; the tree is operated by
  keyboard; axe-core finds no serious or critical WCAG 2 A/AA violations on 17 page states,
  including all explorer views on a 375-pixel screen in dark mode.
- WAI-ARIA Authoring Practices: tree view pattern, used for the file tree's roles and keys.
