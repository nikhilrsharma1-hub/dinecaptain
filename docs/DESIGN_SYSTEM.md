# DineCaptain design system

One token-based system, tuned for four very different working environments.

## Principles

1. **Most urgent thing first.** Every screen leads with what needs a person now (an unacknowledged request, a late ticket), then everything else.
2. **Honest status.** The UI never says "attended", "paid" or "empty" unless a person or a verified provider confirmed it. Stale camera data shows as *unknown*, never as *vacant*.
3. **Colour plus shape.** Status is always carried by a label or icon as well as colour, so it survives colour-blindness and glare.
4. **Designed states.** Empty, loading, error, stale and offline states are part of each screen, not defaults.
5. **Legible by contract.** All text meets WCAG 2.2 AA in light and dark (enforced by automated axe tests).

## Surfaces

| Surface | Environment | Treatment |
| --- | --- | --- |
| Management | Desktop/tablet | Light or dark, calm, dense but scannable; E-Operator briefing and live floor as heroes |
| Staff PWA | Phone, one hand, moving | Brand header, one primary action per task card, 48 px+ targets, escalation timer on every new task, English/Hindi |
| Kitchen display | Wall tablet, heat and glare, 1 to 2 m | Always dark, 17 to 26 px type, ticket colour + flame icon for late, allergy banner, 56 px bump buttons |
| Guest PWA | Diner's own phone | The restaurant's brand colour and display face, FSSAI veg/non-veg marks, sticky cart, no login |

## Tokens

Defined in `apps/web/src/styles/tokens.css` as HSL channels, exposed to Tailwind in `tailwind.config.ts`.

| Group | Tokens | Notes |
| --- | --- | --- |
| Neutrals | `canvas`, `surface`, `surface-2/3`, `ink`, `ink-2`, `ink-3`, `line`, `line-strong` | Lean toward the brand indigo; `ink-3` is the quietest text that still passes AA |
| Brand | `brand`, `brand-strong`, `brand-soft`, `brand-ink` | Default "neel" indigo `#282C80`; replaced per tenant |
| Accent | `accent`, `accent-soft`, `accent-ink`, `accent-text` | Marigold; the E-Operator's voice and small highlights only |
| Status | `ok`, `warn`, `crit`, `info` (+ `-soft`) | Fixed meaning; never overridden by tenants |
| Food marks | `veg`, `nonveg` | FSSAI green dot / brown triangle |

Type: Plus Jakarta Sans (UI), Noto Sans Devanagari (Hindi), tenant display face (demo: Young Serif). Scale 11 / 12 / 13 / 14 / 16 / 18 / 22 / 28 / 36 / 48 px. Radius 6 to 28 px. Numbers use tabular figures.

Dark mode is a full token set (`[data-theme="dark"]`). Any subtree can opt back into light with `data-theme="light"`; the tenant guest app and the E-Operator hero do this.

## White-label theming

`apps/web/src/lib/theme.ts` derives the brand tokens from one hex colour. If white text on that colour is
below 4.5:1, the filled shade is darkened until it passes and the original is kept for tints. Unit tests
cover pale yellow, pink, white and dark colours. Status colours and neutrals are never tenant-controlled.

## Components (so far)

`Button`, `IconButton`, `Badge`, `Dot`, `Card`, `Stat`, `SectionTitle`, `Segmented`, `Avatar`, `Sheet` (bottom sheet / drawer), `Logo` in `apps/web/src/ui/`.
Screen-level patterns live with the prototype screens and will be promoted into `ui/` as the real app is built.
