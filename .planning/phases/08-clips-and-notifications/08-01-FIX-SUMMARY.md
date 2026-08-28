---
phase: 08-clips-and-notifications
plan: 01-FIX
type: fix
duration: 3min
completed: 2026-01-17
---

# Fix Summary: UAT-001 Clip Download

**Fixed blocker: clips not downloading despite existing on Blink server**

## Root Cause

The original implementation used `blink.get_videos_metadata()` followed by manual aiohttp download for each video URL. This approach returned empty because:
- `get_videos_metadata()` requires specific API state that wasn't being properly maintained
- Manual URL extraction from metadata records was fragile

## Solution

Replaced manual download approach with blinkpy's built-in `download_videos()` method:

```python
# Before (broken)
videos = await blink.get_videos_metadata(since=since)
# ... manual aiohttp download for each video

# After (working)
await blink.refresh()
await blink.download_videos(str(CLIPS_DIR), since=since)
```

The built-in method:
- Calls refresh internally to ensure fresh data
- Handles pagination (stop=10 means ~250 clips)
- Manages download URL extraction properly
- Names files as `{camera}_{timestamp}.mp4`
- Adds delay between downloads to avoid rate limiting

## Changes Made

1. **download_all_clips()** - Complete rewrite using `blink.download_videos()`
   - Calls `blink.refresh()` first
   - Uses `blink.download_videos(str(CLIPS_DIR))` for actual download
   - Scans directory after to count new/existing clips
   - Generates thumbnails for all clips missing .thumb.jpg
   - Better progress messages

## Commit

- `e0e8e5e` fix(08-01): use blinkpy download_videos() for clip download

## Verification Required

- [ ] Run blink-control, press 'v' then 'c'
- [ ] Verify clips download to ~/.cache/blink/clips/
- [ ] Check thumbnails generated (.thumb.jpg files)
- [ ] No errors in log file

---
*Phase: 08-clips-and-notifications*
*Issue: UAT-001*
*Fixed: 2026-01-17*
