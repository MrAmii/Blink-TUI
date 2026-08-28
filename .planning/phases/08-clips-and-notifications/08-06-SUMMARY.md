---
phase: 08-clips-and-notifications
plan: 06
subsystem: stream-recording
tags: [recording, ffmpeg, livestream, manual-capture]

# Dependency graph
requires:
  - phase: 03-01
    provides: launch_live_stream(), BlinkLiveStream
  - phase: 08-01
    provides: generate_thumbnail(), CLIPS_DIR
provides:
  - start_recording() async function
  - stop_recording() function
  - Manual recording via 's' key in feed view
affects: []

# Tech tracking
tech-stack:
  added: []
  patterns: [subprocess recording, timer display, cleanup on exit]

key-files:
  created: []
  modified: [scripts/blink-control.py]

key-decisions:
  - "5-minute max recording time to prevent huge files"
  - "Filename format: {camera}-{timestamp}-manual.mp4"
  - "REC indicator with live timer in title bar"
  - "Auto-stop recording on exit or timeout"

patterns-established:
  - "Recording state management in feed view"
  - "ffmpeg subprocess capture from livestream relay"

issues-created: []

# Metrics
duration: 5min
completed: 2026-01-18
---

# Phase 8 Plan 6: Manual Stream Recording Summary

**Record livestream to local clips with 's' key in feed view**

## Performance

- **Duration:** 5 min
- **Started:** 2026-01-18
- **Completed:** 2026-01-18
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments

- 's' key toggles recording in feed view
- start_recording() initializes livestream and ffmpeg capture
- stop_recording() cleans up and generates thumbnail
- REC indicator with timer (●REC 00:42) in title bar
- 5-minute max recording with auto-stop
- Recording cleanup on 'q' exit
- Instructions change to show "s:Stop Recording" while active
- Clips saved as {camera}-{timestamp}-manual.mp4

## Task Commits

1. **Task 1 & 2: Manual stream recording** - `f707858` (feat)

## Files Modified

- `scripts/blink-control.py` - Added start_recording(), stop_recording(), 's' key handler, timer display

## Usage

```bash
# In feed view:
# - Press 's' to start recording
# - Timer shows in title bar: [●REC 00:42]
# - Press 's' again to stop
# - Recording saved to ~/.cache/blink/clips/
# - Thumbnail auto-generated
```

## Decisions Made

- Max 5 minutes (300s) to prevent huge files
- ffmpeg captures from local relay URL
- Filename includes "-manual" suffix to distinguish from motion clips
- Timer updates every loop iteration (~100ms)

## Deviations from Plan

None - plan executed as written.

## Issues Encountered

None

## Phase 8 Complete

All 6 plans in Phase 8 (Clips and Notifications) are now complete:
- 08-01: Clip download with thumbnails
- 08-02: Clips list UI with thumbnails
- 08-03: Clip sync with deletion
- 08-04: Motion alerts - auto livestream
- 08-05: Background alert mode
- 08-06: Manual stream recording

---
*Phase: 08-clips-and-notifications*
*Completed: 2026-01-18*
