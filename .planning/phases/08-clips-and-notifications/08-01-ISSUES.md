# UAT Issues: Phase 8 Plan 1

**Tested:** 2026-01-17
**Source:** .planning/phases/08-clips-and-notifications/08-01-SUMMARY.md
**Tester:** User via /gsd:verify-work

## Open Issues

None

## Resolved Issues

### UAT-001: Clip download returns no clips despite clips existing on Blink server

**Discovered:** 2026-01-17
**Resolved:** 2026-01-17
**Phase/Plan:** 08-01
**Severity:** Blocker
**Feature:** Clip download from Blink servers
**Description:** User has 2-3 clips on Blink server, but pressing 'c' to sync shows "No clips found" immediately. The download_all_clips() function appears to return empty from blink.get_videos_metadata().
**Expected:** Should find and download the clips from Blink servers
**Actual:** API returns empty, no clips downloaded

**Root cause:** Manual implementation using `get_videos_metadata()` + aiohttp download doesn't properly handle blinkpy's API state requirements.

**Fix:** Replaced with blinkpy's built-in `download_videos()` method which handles pagination, URL extraction, and rate limiting correctly. Added `blink.refresh()` call before download.

**Commit:** `e0e8e5e` fix(08-01): use blinkpy download_videos() for clip download

---
*Phase: 08-clips-and-notifications*
*Plan: 01*
*Tested: 2026-01-17*
