---
phase: 08-clips-and-notifications
plan: 01
subsystem: clips
tags: [blinkpy, ffmpeg, thumbnails, aiohttp]

# Dependency graph
requires:
  - phase: 01-foundation
    provides: BlinkController, config system
provides:
  - CLIPS_DIR constant
  - download_all_clips() function
  - generate_thumbnail() function
  - get_clip_thumbnail() helper
affects: [08-02-clips-list-ui, 08-03-clip-sync]

# Tech tracking
tech-stack:
  added: [ffmpeg (thumbnail extraction)]
  patterns: [clip naming convention, thumbnail naming convention]

key-files:
  created: []
  modified: [scripts/blink-control.py]

key-decisions:
  - "Clip naming: {camera}_{timestamp}.mp4"
  - "Thumbnail naming: {clip}.thumb.jpg (same base name)"
  - "Skip existing clips during download"
  - "Generate missing thumbnails for existing clips"

patterns-established:
  - "CLIPS_DIR at ~/.cache/blink/clips/"
  - "Thumbnails alongside clips with .thumb.jpg extension"

issues-created: []

# Metrics
duration: 2min
completed: 2026-01-17
---

# Phase 8 Plan 1: Clip Download with Thumbnails Summary

**Clip download from Blink servers with ffmpeg thumbnail generation to ~/.cache/blink/clips/**

## Performance

- **Duration:** 2 min
- **Started:** 2026-01-17T12:19:22Z
- **Completed:** 2026-01-17T12:21:32Z
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments
- Clip download from Blink servers with progress display
- Thumbnail extraction using ffmpeg (first frame)
- Smart skip for existing clips with missing thumbnail generation
- 'c' key in camera list view triggers download

## Task Commits

Each task was committed atomically:

1. **Task 1: Set up clip storage and download clips** - `c8e1bfd` (feat)
2. **Task 2: Generate thumbnails from clips** - `11be8ef` (feat)

**Plan metadata:** (pending)

## Files Created/Modified
- `scripts/blink-control.py` - Added CLIPS_DIR, download_all_clips(), generate_thumbnail(), get_clip_thumbnail()

## Decisions Made
- Clip naming convention: `{camera}_{timestamp}.mp4` for unique identification
- Thumbnail naming: same base name with `.thumb.jpg` extension
- Use ffmpeg `-vframes 1` for fast first-frame extraction
- Generate thumbnails on-the-fly during download
- Also generate missing thumbnails for already-downloaded clips

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None

## Next Phase Readiness
- CLIPS_DIR established and clips downloadable
- Thumbnails ready for clips list UI (08-02)
- Ready for 08-02-PLAN.md (Clips list UI with thumbnails)

---
*Phase: 08-clips-and-notifications*
*Completed: 2026-01-17*
