# Roadmap: Blink TUI

## Overview

Build a terminal-based security camera interface from the ground up: establish blinkpy connectivity, create the camera list UI matching ac-control's style, implement live video feed rendering via Kitty graphics protocol, add camera controls with keyboard shortcuts, enable CLI direct access, and polish for production use.

## Milestones

- [x] **Milestone 1**: Core TUI Application (Phases 1-8)
- [ ] **Milestone 2**: Packaging & Distribution (Phases 9-11) — See milestones/M2-packaging.md

## Domain Expertise

None

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

- [x] **Phase 1: Foundation** — Project structure, config file, blinkpy connection
- [x] **Phase 2: Camera List UI** — Camera menu with selection, ac-control styling
- [x] **Phase 3: Live Feed** — Kitty graphics rendering, camera snapshots, auto-refresh, live stream
- [ ] **Phase 4: Camera Controls** — Control strip, keyboard shortcuts, confirmations
- [ ] **Phase 5: CLI Integration** — Direct camera access via arguments, wrapper script
- [ ] **Phase 6: Polish** — Error handling, loading states, edge cases
- [x] **Phase 7: Enhancements** — Screen resize, custom camera names
- [x] **Phase 8: Clips and Notifications** — Stream recording, motion clips, notifications, login

## Phase Details

### Phase 1: Foundation
**Goal**: Establish project structure with config file handling and authenticated blinkpy connection
**Depends on**: Nothing (first phase)
**Research**: Likely (external API integration)
**Research topics**: blinkpy authentication flow, API initialization, credential storage patterns
**Plans**: TBD

Plans:
- [x] 01-01: Project structure and config file
- [x] 01-02: Blinkpy authentication and connection

### Phase 2: Camera List UI
**Goal**: Interactive camera selection menu with ac-control visual styling
**Depends on**: Phase 1
**Research**: Unlikely (follows ac-control patterns)

Plans:
- [x] 02-01: Camera list display with curses
- [x] 02-02: Selection navigation and ac-control styling

### Phase 3: Live Feed
**Goal**: Display camera snapshots in terminal using Kitty graphics protocol with refresh capability
**Depends on**: Phase 2
**Research**: Complete
**Research findings**: Blinkpy provides snapshots (not true live video) via snap_picture()/refresh()/image_from_cache. Kitty graphics uses escape sequences with base64-encoded images. Direct Kitty graphics transmission works better than pixcat for Ghostty. Live stream uses BlinkLiveStream relay with patched blinkpy (readexactly). Rate limit: 30-60s between refreshes.

Plans:
- [x] 03-01: Kitty graphics protocol integration
- [x] 03-02: Video frame streaming from blinkpy
- [x] 03-03: Auto-refresh and display modes

### Phase 4: Camera Controls
**Goal**: Control strip UI with keyboard shortcuts and confirmation dialogs
**Depends on**: Phase 3
**Research**: Unlikely (blinkpy methods + internal UI patterns)
**Plans**: TBD

Plans:
- [ ] 04-01: Control strip UI and keyboard shortcuts
- [ ] 04-02: Confirmation dialogs for siren and arm/disarm

### Phase 5: CLI Integration
**Goal**: Direct camera access via command line arguments and wrapper script
**Depends on**: Phase 4
**Research**: Unlikely (standard argparse patterns)
**Plans**: TBD

Plans:
- [ ] 05-01: CLI argument parsing and direct camera access
- [ ] 05-02: Wrapper script in ~/dotfiles/bin/

### Phase 6: Polish
**Goal**: Production-ready error handling, loading states, and edge case coverage
**Depends on**: Phase 5
**Research**: Unlikely (internal patterns)
**Plans**: TBD

Plans:
- [ ] 06-01: Error handling and loading states
- [ ] 06-02: Edge cases and final testing

### Phase 7: Enhancements
**Goal**: Quality of life improvements - resize handling, custom names
**Depends on**: Phase 3 (can be done before Phase 4-6)
**Research**: Unlikely

Plans:
- [x] 07-01: Screen resize detection and auto-redraw
- [x] 07-02: Custom camera names with config storage

### Phase 8: Clips and Notifications
**Goal**: Stream recording, motion clips, and notification support
**Depends on**: Phase 7
**Research**: Complete
**Research findings**: blinkpy provides get_videos_metadata() for clip listing, download_videos() for download, sync_module.check_new_videos() for motion detection. Thumbnails via ffmpeg. Background mode for always-on alerts.

Plans:
- [x] 08-01: Clip download with thumbnails
- [x] 08-02: Clips list UI with thumbnails
- [x] 08-03: Clip sync with deletion
- [x] 08-04: Motion alerts - auto livestream
- [x] 08-05: Background alert mode
- [x] 08-06: Manual stream recording
- [x] 08-07: Arm/disarm with confirmation (added)
- [x] 08-08: Clip save feature (added)
- [x] 08-09: Interactive login screen (added)

### Phase 9: Project Structure
**Goal**: Restructure code as proper Python package for pip/pipx installation
**Depends on**: Phase 8
**Research**: Unlikely (standard Python packaging)

Plans:
- [x] 09-01: Package scaffolding (pyproject.toml, directories)
- [x] 09-02: Migrate core modules (config, controller, graphics, motion, clips)
- [ ] 09-03: Migrate UI modules (widgets, login, camera_list)
- [ ] 09-04: Migrate views (feed_view, clips_view)
- [ ] 09-05: CLI entry point and installation test

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 7 → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Foundation | 2/2 | Complete | 2026-01-09 |
| 2. Camera List UI | 2/2 | Complete | 2026-01-10 |
| 3. Live Feed | 3/3 | Complete | 2026-01-11 |
| 4. Camera Controls | 0/2 | Not started | - |
| 5. CLI Integration | 0/2 | Not started | - |
| 6. Polish | 0/2 | Not started | - |
| 7. Enhancements | 2/2 | Complete | 2026-01-17 |
| 8. Clips and Notifications | 9/9 | Complete | 2026-01-19 |
| 9. Project Structure | 2/5 | In progress | - |
