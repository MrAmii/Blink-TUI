---
phase: 08-clips-and-notifications
plan: 03
subsystem: clip-sync
tags: [sync, deletion, blinkpy]

# Dependency graph
requires:
  - phase: 08-01
    provides: CLIPS_DIR, generate_thumbnail(), get_clip_thumbnail()
  - phase: 08-02
    provides: get_local_clips(), clips view UI
provides:
  - get_server_clip_ids() async function
  - get_local_clip_ids() function
  - compare_clips() function
  - sync_clips() async function
  - Two-way sync capability
affects: []

# Tech tracking
tech-stack:
  added: [slugify]
  patterns: [two-way sync, set comparison]

key-files:
  created: []
  modified: [scripts/blink-control.py]

key-decisions:
  - "Use slugify to match blinkpy's filename generation for ID comparison"
  - "Delete local clips that are marked deleted on server"
  - "Show sync summary: +X new, -Y removed"

patterns-established:
  - "Set-based comparison for sync operations"
  - "Progress status updates during long operations"

issues-created: []

# Metrics
duration: 5min
completed: 2026-01-17
---

# Phase 8 Plan 3: Clip Sync with Deletion Summary

**Two-way clip sync: download new clips, delete removed ones**

## Performance

- **Duration:** 5 min
- **Started:** 2026-01-17
- **Completed:** 2026-01-17
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments

- Sync comparison logic using set operations
- get_server_clip_ids() fetches clip IDs from Blink server
- get_local_clip_ids() scans local CLIPS_DIR
- compare_clips() identifies to_download, to_delete, synced
- sync_clips() performs two-way sync with progress display
- Deletes local clips removed from server (including thumbnails)
- Downloads new clips from server with thumbnail generation
- Shows sync summary: "+X new, -Y removed" or "Already synced"

## Task Commits

1. **Task 1: Build sync comparison logic** - `f4e5db1` (feat)
2. **Task 2: Implement sync with deletion and progress** - `f470d8e` (feat)

## Files Modified

- `scripts/blink-control.py` - Added sync functions and updated 'c' key handlers

## Decisions Made

- Use slugify to generate clip IDs matching blinkpy's filename format
- Delete local clips when they're marked deleted on server
- Clean up thumbnail files when clips are deleted

## Deviations from Plan

None - plan executed as written.

## Issues Encountered

None

## Next Phase Readiness

- Two-way sync complete
- Ready for 08-04-PLAN.md (Motion alerts - auto livestream)

---
*Phase: 08-clips-and-notifications*
*Completed: 2026-01-17*
