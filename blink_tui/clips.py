"""Clip management and synchronization.

Handles:
- Local clip storage (~/.cache/blink/clips/)
- Thumbnail generation via ffmpeg
- Server-to-local clip sync
- Clip deletion and cleanup
"""

import curses
import logging
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import CLIPS_DIR, CACHE_DIR, get_camera_nickname

logger = logging.getLogger(__name__)


def generate_thumbnail(video_path, output_path=None):
    """Generate thumbnail from video using ffmpeg.

    Args:
        video_path: Path to the video file
        output_path: Path for thumbnail (default: same name with .thumb.jpg)

    Returns:
        Path to thumbnail if successful, None if failed
    """
    video_path = Path(video_path)
    if output_path is None:
        output_path = video_path.with_suffix('.thumb.jpg')
    else:
        output_path = Path(output_path)

    try:
        # Use ffmpeg to extract first frame as thumbnail
        result = subprocess.run(
            [
                'ffmpeg', '-y',
                '-i', str(video_path),
                '-vframes', '1',
                '-f', 'image2',
                str(output_path)
            ],
            capture_output=True,
            timeout=30
        )

        if result.returncode == 0 and output_path.exists():
            logger.info(f"Generated thumbnail: {output_path}")
            return output_path
        else:
            logger.error(f"ffmpeg failed for {video_path}: {result.stderr.decode()[:200]}")
            return None
    except subprocess.TimeoutExpired:
        logger.error(f"Thumbnail generation timed out for {video_path}")
        return None
    except FileNotFoundError:
        logger.error("ffmpeg not found - cannot generate thumbnails")
        return None
    except Exception as e:
        logger.error(f"Error generating thumbnail for {video_path}: {e}")
        return None


def get_clip_thumbnail(clip_path):
    """Get thumbnail path for a clip, or None if doesn't exist.

    Args:
        clip_path: Path to the clip file

    Returns:
        Path to thumbnail if exists, None otherwise
    """
    clip_path = Path(clip_path)
    thumb_path = clip_path.with_suffix('.thumb.jpg')
    return thumb_path if thumb_path.exists() else None


def get_local_clips():
    """Scan CLIPS_DIR for downloaded clips.

    Returns:
        List of dicts sorted by timestamp descending: [{path, camera, timestamp, thumbnail_path}]
    """
    clips = []

    if not CLIPS_DIR.exists():
        return clips

    for mp4_file in CLIPS_DIR.glob("*.mp4"):
        filename = mp4_file.stem  # without extension

        # Check if this is a local recording (has -live or -manual suffix)
        is_local_recording = filename.endswith('-live') or filename.endswith('-manual')

        # Extract camera name and date/time from filename
        # Local format: {camera}-{date}t{time}-live.mp4 or {camera}-{date}t{time}-manual.mp4
        # Blink format: {device-serial}-{date}t{time}-{tz}.mp4
        match = re.search(r'^(.+?)-(\d{4}-\d{2}-\d{2})t(\d{2})-(\d{2})-(\d{2})', filename)

        if match:
            camera_id = match.group(1)
            date_str = match.group(2)
            hour = match.group(3)
            minute = match.group(4)
            second = match.group(5)
            time_str = f"{hour}:{minute}:{second}"

            # Get camera nickname
            # For Blink clips, camera_id is device serial (uppercase)
            # For local clips, camera_id is already the nickname (lowercase with dashes)
            if is_local_recording:
                # Local recording - camera_id is the slugified nickname
                camera_name = camera_id.replace('-', ' ').title()
            else:
                # Blink clip - camera_id is device serial
                camera_name = get_camera_nickname(camera_id.upper())

            try:
                ts_parsed = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")

                if is_local_recording:
                    # Local recordings use local time - just add local timezone
                    ts = ts_parsed.astimezone()
                else:
                    # Blink clips are UTC - convert to local
                    ts_utc = ts_parsed.replace(tzinfo=timezone.utc)
                    ts = ts_utc.astimezone()

                timestamp_display = ts.strftime("%m/%d %I:%M %p")
            except ValueError:
                ts = datetime.min.replace(tzinfo=timezone.utc)
                timestamp_display = f"{date_str} {time_str}"
        else:
            ts = datetime.min.replace(tzinfo=timezone.utc)
            timestamp_display = filename
            camera_name = "Unknown"

        # Get or generate thumbnail
        thumb_path = get_clip_thumbnail(mp4_file)
        if thumb_path is None:
            # No thumbnail exists - generate one
            thumb_path = generate_thumbnail(mp4_file)

        clips.append({
            'path': mp4_file,
            'camera': camera_name,
            'timestamp': ts,
            'timestamp_display': timestamp_display,
            'thumbnail_path': thumb_path
        })

    # Sort by timestamp descending (newest first)
    clips.sort(key=lambda c: c['timestamp'], reverse=True)
    return clips


async def download_all_clips(blink, stdscr=None, since=None):
    """Download all motion clips from Blink servers.

    Args:
        blink: Blink instance
        stdscr: curses window for progress updates (optional)
        since: datetime to filter clips from (optional, defaults to all clips)

    Returns:
        List of clip paths in CLIPS_DIR
    """
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)

    # Get existing clips before download to count new ones
    existing_clips = set(CLIPS_DIR.glob("*.mp4"))

    # Default to getting all clips if no since date provided
    # blinkpy uses last_refresh if since=None, which would miss older clips
    if since is None:
        since = "2020-01-01"

    try:
        # Show progress
        if stdscr:
            h, w = stdscr.getmaxyx()
            stdscr.addstr(h - 1, 2, "Fetching clip list...".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

        if stdscr:
            stdscr.addstr(h - 1, 2, "Downloading clips...".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

        # Use blinkpy's built-in download_videos method
        # This handles pagination, URL extraction, and rate limiting
        await blink.download_videos(str(CLIPS_DIR), since=since)

        # Scan for all clips now in directory
        all_clips = list(CLIPS_DIR.glob("*.mp4"))
        new_clips = [c for c in all_clips if c not in existing_clips]

        if stdscr:
            if new_clips:
                stdscr.addstr(h - 1, 2, f"Downloaded {len(new_clips)} new clips.".ljust(w - 4), curses.A_DIM)
            elif all_clips:
                stdscr.addstr(h - 1, 2, f"No new clips. {len(all_clips)} clips in library.".ljust(w - 4), curses.A_DIM)
            else:
                stdscr.addstr(h - 1, 2, "No clips found on Blink servers.".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

        # Generate thumbnails for any clips missing them
        if stdscr and all_clips:
            stdscr.addstr(h - 1, 2, "Generating thumbnails...".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

        for clip_path in all_clips:
            if not get_clip_thumbnail(clip_path):
                generate_thumbnail(clip_path)

        if stdscr:
            stdscr.addstr(h - 1, 2, f"Ready. {len(all_clips)} clips available.".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

        return all_clips

    except Exception as e:
        logger.exception(f"Error downloading clips: {e}")
        if stdscr:
            h, w = stdscr.getmaxyx()
            stdscr.addstr(h - 1, 2, f"Download error: {e}"[:w-4].ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

    return list(CLIPS_DIR.glob("*.mp4"))


async def get_server_clip_ids(blink):
    """Get set of clip identifiers from Blink server.

    Returns:
        Dict mapping clip_id -> video metadata for clips on server
    """
    from slugify import slugify

    videos = await blink.get_videos_metadata(since="2020-01-01")
    server_clips = {}

    for video in videos:
        device_name = video.get('device_name', 'unknown')
        created_at = video.get('created_at', '')
        is_deleted = video.get('deleted', False)

        if is_deleted:
            continue

        # Generate the same ID that blinkpy uses for filenames
        clip_id = slugify(f"{device_name}-{created_at}")
        server_clips[clip_id] = video

    return server_clips


def get_local_clip_ids():
    """Get set of clip identifiers from local storage.

    Returns:
        Dict mapping clip_id -> file path for local clips
    """
    local_clips = {}

    if not CLIPS_DIR.exists():
        return local_clips

    for mp4_file in CLIPS_DIR.glob("*.mp4"):
        clip_id = mp4_file.stem  # Filename without extension
        local_clips[clip_id] = mp4_file

    return local_clips


def compare_clips(server_clips, local_clips):
    """Compare server and local clips to determine sync actions.

    Args:
        server_clips: Dict of clip_id -> metadata from server
        local_clips: Dict of clip_id -> path from local

    Returns:
        Dict with 'to_download', 'to_delete', 'synced' sets of clip IDs
    """
    server_ids = set(server_clips.keys())
    local_ids = set(local_clips.keys())

    return {
        'to_download': server_ids - local_ids,  # New clips on server
        'to_delete': local_ids - server_ids,    # Removed from server
        'synced': server_ids & local_ids        # Already in sync
    }


async def sync_clips(blink, stdscr=None):
    """Sync local clips with Blink server (download new, delete removed).

    Args:
        blink: Blink instance
        stdscr: curses window for progress updates (optional)

    Returns:
        Dict with sync results: {'downloaded': int, 'deleted': int, 'synced': int}
    """
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)

    def show_status(msg):
        if stdscr:
            h, w = stdscr.getmaxyx()
            stdscr.addstr(h - 1, 2, msg[:w-4].ljust(w - 4), curses.A_DIM)
            stdscr.refresh()

    try:
        show_status("Fetching server clips...")
        server_clips = await get_server_clip_ids(blink)

        show_status("Checking local clips...")
        local_clips = get_local_clip_ids()

        comparison = compare_clips(server_clips, local_clips)
        to_download = comparison['to_download']
        to_delete = comparison['to_delete']
        synced = comparison['synced']

        downloaded = 0
        deleted = 0

        # Delete clips removed from server
        if to_delete:
            show_status(f"Removing {len(to_delete)} deleted clips...")
            for clip_id in to_delete:
                clip_path = local_clips[clip_id]
                thumb_path = clip_path.with_suffix('.thumb.jpg')

                try:
                    clip_path.unlink()
                    if thumb_path.exists():
                        thumb_path.unlink()
                    deleted += 1
                    logger.info(f"Deleted clip: {clip_path.name}")
                except Exception as e:
                    logger.error(f"Failed to delete {clip_path}: {e}")

        # Download new clips from server
        if to_download:
            show_status(f"Downloading {len(to_download)} new clips...")
            # Use blinkpy's download_videos which handles the actual download
            await blink.download_videos(str(CLIPS_DIR), since="2020-01-01")

            # Generate thumbnails for new clips
            show_status("Generating thumbnails...")
            for clip_id in to_download:
                clip_path = CLIPS_DIR / f"{clip_id}.mp4"
                if clip_path.exists() and not get_clip_thumbnail(clip_path):
                    generate_thumbnail(clip_path)
                    downloaded += 1

        # Build summary
        result = {
            'downloaded': downloaded,
            'deleted': deleted,
            'synced': len(synced)
        }

        # Show summary
        if downloaded == 0 and deleted == 0:
            show_status(f"Already synced. {len(synced)} clips.")
        else:
            parts = []
            if downloaded > 0:
                parts.append(f"+{downloaded} new")
            if deleted > 0:
                parts.append(f"-{deleted} removed")
            show_status(f"Sync complete: {', '.join(parts)}")

        return result

    except Exception as e:
        logger.exception(f"Error syncing clips: {e}")
        show_status(f"Sync error: {e}")
        return {'downloaded': 0, 'deleted': 0, 'synced': 0}
