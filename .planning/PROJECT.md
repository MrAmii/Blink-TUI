# Blink TUI

## What This Is

A terminal-based interface for monitoring and controlling Blink security cameras. Displays a camera list, shows live video feeds using Kitty graphics protocol, and provides keyboard shortcuts for camera controls. Designed to run as a persistent tmux panel for always-on security monitoring.

## Core Value

Live feed viewing in the terminal — being able to see the camera feed without leaving the terminal is the killer feature.

## Requirements

### Validated

(None yet — ship to validate)

### Active

- [ ] Camera list menu with selection
- [ ] Live video feed display using Kitty graphics protocol (Ghostty compatible)
- [ ] Control strip with keyboard shortcuts: [l] Light, [m] Mute, [M] Motion Detection, [a] Arm/Disarm, [S] Siren, [q] Back to menu
- [ ] CLI arguments for direct camera access (e.g., `blink driveway`)
- [ ] HQ/LQ quality toggle for resource management
- [ ] Confirmation dialogs for sensitive actions (Siren, Arm/Disarm)
- [ ] Config file for Blink credentials
- [ ] Consistent styling with ac-control (rounded boxes, async architecture)

### Out of Scope

- Motion event history — browsing past events is v2+ scope
- Multi-camera split view — simultaneous viewing adds complexity, single camera focus for v1

## Context

**Reference implementation:** `~/dotfiles/scripts/ac-control.py` provides the style guide:
- Rounded Unicode box borders (╭╮╰╯─│)
- Decorative titles (═══ TITLE ═══)
- Async architecture with asyncio
- Terminal default colors via curses.use_default_colors()
- Mouse support alongside keyboard navigation
- CLI arguments for quick actions

**Terminal:** Ghostty with Kitty graphics protocol support for real image rendering.

**Library:** blinkpy for Blink API integration.

**Current cameras:** One camera named "driveway" — but should support multiple cameras when added.

**Deployment:** Wrapper script in `~/dotfiles/bin/blink` calling main Python script in `~/dotfiles/scripts/`.

## Constraints

- **Tech stack**: Python + curses + blinkpy — user specified
- **Graphics**: Kitty graphics protocol for video frames — required for Ghostty
- **Style**: Must match ac-control visual language — consistency across dotfiles TUIs

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Kitty graphics for video | Ghostty supports it, enables real video frames in terminal | — Pending |
| Config file for credentials | Matches ac-control pattern, simple | — Pending |
| Confirm siren + arm/disarm | Security-sensitive actions warrant user confirmation | — Pending |
| HQ/LQ quality modes | Resource management for always-on tmux usage | — Pending |

---
*Last updated: 2026-01-09 after initialization*
