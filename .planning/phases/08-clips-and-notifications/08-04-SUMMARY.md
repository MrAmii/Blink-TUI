---
phase: 08-clips-and-notifications
plan: 04
subsystem: motion-alerts
tags: [motion, livestream, background-task, mpv]

# Dependency graph
requires:
  - phase: 03-01
    provides: launch_live_stream()
  - phase: 08-03
    provides: get_videos_metadata() usage pattern
provides:
  - check_for_motion() async function
  - motion_poll_task() background task
  - stop_motion_polling() function
  - Motion alert toggle ('m' key)
affects: [08-05-background-mode]

# Tech tracking
tech-stack:
  added: []
  patterns: [background polling, video ID tracking, cooldown rate limiting]

key-files:
  created: []
  modified: [scripts/blink-control.py]

key-decisions:
  - "Poll every 15 seconds for new motion clips"
  - "30 second cooldown between alerts for same camera"
  - "Track video IDs to detect new clips"
  - "'m' key toggles motion alerts on/off"

patterns-established:
  - "Background asyncio task for polling"
  - "State dict for tracking last known values"
  - "Callback pattern for motion handling"

issues-created: []

# Metrics
duration: 8min
completed: 2026-01-17
---

# Phase 8 Plan 4: Motion Alerts - Auto Livestream Summary

**Motion detection that automatically launches livestream in mpv**

## Performance

- **Duration:** 8 min
- **Started:** 2026-01-17
- **Completed:** 2026-01-17
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments

- Motion detection via video ID tracking
- Background polling every 15 seconds
- 30 second cooldown prevents alert spam per camera
- Auto-launches mpv livestream when motion detected
- Motion alerts toggle with 'm' key
- [Motion Alerts ON] indicator in camera list
- Graceful error handling for network issues
- Proper cleanup on TUI exit

## Task Commits

1. **Task 1: Implement motion detection polling** - `b2251b1` (feat)
2. **Task 2: Auto-launch livestream on motion** - `e9d5b91` (feat)
3. **Motion toggle feature** - `dee3e66` (feat)

## Files Modified

- `scripts/blink-control.py` - Added motion detection functions, background task, toggle

## Decisions Made

- Poll interval: 15 seconds (balance between responsiveness and API limits)
- Cooldown: 30 seconds per camera (prevent notification spam)
- Detection method: Track video IDs, not count (more reliable)
- Toggle: 'm' key for user control

## Deviations from Plan

Added toggle feature ('m' key) beyond original plan for better UX.

## Issues Encountered

None

## Next Phase Readiness

- Motion alerts working
- Ready for 08-05-PLAN.md (Background alert mode)

---
*Phase: 08-clips-and-notifications*
*Completed: 2026-01-17*
