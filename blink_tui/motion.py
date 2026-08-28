"""Motion detection and alerting.

Provides:
- Motion clip polling from Blink API
- Suspend/resume detection to avoid false alerts
- Motion callback system for notifications
- Cooldown management between alerts
"""

import asyncio
import logging
import time

from .config import get_last_stream_time

logger = logging.getLogger(__name__)

# Motion detection state
_motion_state = {
    'last_video_count': 0,
    'last_video_ids': set(),
    'last_alert_times': {},  # camera_name -> timestamp
    'polling_enabled': False,
    'last_poll_time': 0,  # monotonic time of last successful poll
    'last_poll_wallclock': 0,  # wall clock time of last successful poll
    'skip_next_polls': 0,  # number of polls to skip after resume (for network stabilization)
}

# Timing constants
MOTION_POLL_INTERVAL = 15  # seconds between polls
MOTION_ALERT_COOLDOWN = 60  # minimum seconds between alerts for same camera
MANUAL_STREAM_COOLDOWN = 120  # ignore motion alerts for 2 min after any livestream
SUSPEND_DETECTION_THRESHOLD = 45  # if poll gap exceeds this, assume suspend/resume occurred
POST_RESUME_SKIP_POLLS = 3  # skip this many polls after resume to let network stabilize


async def check_for_motion(blink):
    """Check for new motion clips since last check.

    Args:
        blink: Blink instance

    Returns:
        List of camera names with new motion clips
    """
    try:
        # Refresh to get latest state
        await blink.refresh()

        # Get current videos
        videos = await blink.get_videos_metadata(since="2020-01-01")
        current_ids = {v.get('id') for v in videos if v.get('id')}

        # Check for new videos
        new_ids = current_ids - _motion_state['last_video_ids']

        # Update state
        _motion_state['last_video_ids'] = current_ids
        _motion_state['last_video_count'] = len(videos)

        if not new_ids:
            return []

        # Find cameras with new motion
        cameras_with_motion = []
        current_time = time.time()

        for video in videos:
            if video.get('id') in new_ids:
                camera_name = video.get('device_name', 'Unknown')

                # Check cooldown
                last_alert = _motion_state['last_alert_times'].get(camera_name, 0)
                if current_time - last_alert >= MOTION_ALERT_COOLDOWN:
                    cameras_with_motion.append(camera_name)
                    _motion_state['last_alert_times'][camera_name] = current_time
                    logger.info(f"Motion detected: {camera_name}")

        return cameras_with_motion

    except Exception as e:
        logger.error(f"Error checking for motion: {e}")
        return []


async def motion_poll_task(blink, callback):
    """Background task that polls for motion and triggers callbacks.

    Args:
        blink: Blink instance
        callback: Async function to call with camera name when motion detected
    """
    # Initialize with current video state
    try:
        videos = await blink.get_videos_metadata(since="2020-01-01")
        _motion_state['last_video_ids'] = {v.get('id') for v in videos if v.get('id')}
        _motion_state['last_video_count'] = len(videos)
        _motion_state['last_poll_time'] = time.monotonic()
        _motion_state['last_poll_wallclock'] = time.time()
    except Exception as e:
        logger.error(f"Error initializing motion state: {e}")

    _motion_state['polling_enabled'] = True
    logger.info("Motion polling started")

    while _motion_state['polling_enabled']:
        try:
            current_monotonic = time.monotonic()
            current_wallclock = time.time()

            # Check both monotonic and wall-clock time for suspend detection
            # Monotonic may not advance during suspend on some systems,
            # but wall-clock always advances
            monotonic_gap = current_monotonic - _motion_state['last_poll_time']
            wallclock_gap = current_wallclock - _motion_state['last_poll_wallclock']

            # Detect suspend/resume: if wall-clock gap is much larger than expected
            # (even if monotonic gap is small due to suspend behavior)
            suspend_detected = wallclock_gap > SUSPEND_DETECTION_THRESHOLD

            if suspend_detected:
                logger.info(f"Detected suspend/resume (wall-clock gap: {wallclock_gap:.0f}s, monotonic gap: {monotonic_gap:.0f}s), skipping {POST_RESUME_SKIP_POLLS} polls")
                # Skip several polls to let network stabilize after resume
                _motion_state['skip_next_polls'] = POST_RESUME_SKIP_POLLS
                _motion_state['last_poll_time'] = current_monotonic
                _motion_state['last_poll_wallclock'] = current_wallclock

            elif _motion_state['skip_next_polls'] > 0:
                # Still in stabilization period after resume
                _motion_state['skip_next_polls'] -= 1
                _motion_state['last_poll_time'] = current_monotonic
                _motion_state['last_poll_wallclock'] = current_wallclock

                if _motion_state['skip_next_polls'] == 0:
                    # Last skip - reinitialize video state now that network is stable
                    logger.info("Post-resume stabilization complete, reinitializing motion state")
                    try:
                        videos = await blink.get_videos_metadata(since="2020-01-01")
                        _motion_state['last_video_ids'] = {v.get('id') for v in videos if v.get('id')}
                        _motion_state['last_video_count'] = len(videos)
                        logger.info(f"Reinitialized with {len(videos)} videos")
                    except Exception as e:
                        logger.error(f"Error reinitializing motion state: {e}")
                        # Keep skipping if reinitialization fails
                        _motion_state['skip_next_polls'] = 1
                else:
                    logger.debug(f"Skipping poll ({_motion_state['skip_next_polls']} remaining)")
            else:
                # Normal poll - check for motion
                cameras = await check_for_motion(blink)
                _motion_state['last_poll_time'] = current_monotonic
                _motion_state['last_poll_wallclock'] = current_wallclock

                for camera_name in cameras:
                    try:
                        await callback(camera_name)
                    except Exception as e:
                        logger.error(f"Error in motion callback: {e}")

        except Exception as e:
            logger.error(f"Motion poll error: {e}")

        await asyncio.sleep(MOTION_POLL_INTERVAL)

    logger.info("Motion polling stopped")


def stop_motion_polling():
    """Stop the motion polling task."""
    _motion_state['polling_enabled'] = False
