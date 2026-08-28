# Phase 8: Clips and Notifications - Context

**Gathered:** 2026-01-13
**Status:** Ready for planning

<vision>
## How This Should Work

Mirror the Blink Android app experience in the terminal. The core idea is syncing motion-triggered clips from Blink's servers to local storage, with two-way sync:

1. **Download clips** - Fetch all recordings currently held by Blink and store them locally
2. **Sync updates** - When updating, download new recordings and delete local copies of recordings that were removed from Blink's servers (deleted on another device)
3. **Motion alerts** - When the TUI is running and a camera's motion detector goes off, load the livestream and offer the option to view the clip
4. **Manual recording** - Also support manually recording the livestream to a file (lower priority, towards end of phase)

Access to clips from the main TUI - a clips list view accessible from the entry screen.

</vision>

<essential>
## What Must Be Nailed

- **Clip sync** - Download and sync recordings from Blink servers, including deletion sync
- **Motion alerts** - Real-time notification when camera detects motion while TUI is running

Both are equally core to the phase.

</essential>

<boundaries>
## What's Out of Scope

- Push notifications - Only in-app alerts when TUI is running, no desktop notifications
- Clip editing - No trimming, combining, or editing downloaded clips
- Cloud upload - No uploading local recordings back to Blink servers

</boundaries>

<specifics>
## Specific Ideas

- Simple list view of clips, nothing fancy
- Clips open the same way as the live feed (consistent UI, same player/viewer)
- Can delete clips from the list, which syncs deletion back to Blink servers
- Stay true to the TUI ethos - curses, rounded boxes, keyboard-driven

</specifics>

<notes>
## Additional Context

Goal is feature parity with Blink Android app for the terminal. User wants to manage their Blink cameras without leaving the terminal environment.

Manual stream recording is also in scope but comes last after clip sync and motion alerts are working.

</notes>

---

*Phase: 08-clips-and-notifications*
*Context gathered: 2026-01-13*
