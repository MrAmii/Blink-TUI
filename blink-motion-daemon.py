#!/usr/bin/env python3
"""Headless motion-triggered recording daemon.

Separate entry point from the TUI (blink-control.py), sharing the same auth
code (blink_tui.controller.BlinkController / blink_tui.config). Polls Blink
for new motion clips and records the triggering camera's live stream to disk
with ffmpeg.

Never touches curses or stdin/stdout: logs to file only. This is meant to
run unattended (systemd, cron, or just backgrounded) on a headless box, and
a naive `print()` here would just vanish into a service log instead of a
terminal -- or worse, corrupt a TUI session sharing the same terminal.

Recording goes through blinkpy's BlinkLiveStream relay, not a raw ffmpeg
read of get_liveview()'s URL. Blink's liveview API returns an immis://
target -- a proprietary binary protocol ffmpeg cannot read directly -- and
BlinkLiveStream is blinkpy's own client for it: it authenticates to that
target and re-serves the video as plain MPEG-TS over a local TCP socket
(camera.init_livestream() -> stream.url). ffmpeg reads that local relay
instead. This is the same approach blink-control.py's launch_live_stream()
uses for the 'l' key, including the same codec-tag fix (see
record_motion_clip() below) needed for `-c copy` output to work at all.
"""

import argparse
import asyncio
import logging
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blink_tui.config import (
    CACHE_DIR,
    get_camera_nickname,
    get_last_stream_time,
    load_config,
    set_last_stream_time,
)
from blink_tui.controller import BlinkController

DEFAULT_POLL_INTERVAL = 60  # blinkpy warns against polling faster than this
DEFAULT_RECORD_DURATION = 30
DEFAULT_OUTPUT_DIR = CACHE_DIR / "motion-clips"
LOG_FILE = CACHE_DIR / "blink-motion-daemon.log"

# Skip a motion-triggered recording if a live stream (this daemon's own, or
# the interactive TUI's 'l' key) started within this many seconds -- the
# camera can only serve one active stream command at a time.
STREAM_COOLDOWN = 120

logger = logging.getLogger("blink-motion-daemon")


def setup_logging():
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_FILE)
    handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    logging.getLogger("blinkpy").setLevel(logging.INFO)


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def safe_filename_part(name: str) -> str:
    return "".join(c if (c.isalnum() or c in "-_") else "-" for c in name.lower())


async def record_motion_clip(camera, camera_name, output_dir, duration):
    """Record `duration` seconds of camera's live stream to disk."""
    stream = None
    try:
        stream = await camera.init_livestream()
        logger.info(f"{camera_name}: upstream stream target scheme is '{stream.target.scheme}'")

        await stream.start()
        local_url = stream.url

        feed_task = asyncio.create_task(stream.feed())
        await asyncio.sleep(0.5)

        set_last_stream_time()

        output_dir.mkdir(parents=True, exist_ok=True)
        nickname = safe_filename_part(get_camera_nickname(camera_name))
        output_path = output_dir / f"{nickname}_{utc_timestamp()}.mp4"

        # The relay's MPEG-TS carries raw H.264/AAC codec tags the mp4 muxer
        # rejects outright ("Tag [...] incompatible with output codec id").
        # Without these overrides ffmpeg aborts before writing any header at
        # all, silently producing nothing -- same root cause fixed in
        # launch_live_stream()'s tee pipeline for the TUI's 'l' key.
        cmd = [
            "ffmpeg", "-y", "-i", local_url, "-c", "copy",
            "-tag:v:0", "avc1", "-tag:a:0", "mp4a", "-tag:a:1", "mp4a",
            "-t", str(duration), str(output_path),
        ]
        logger.info(f"{camera_name}: recording {duration}s to {output_path}")

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=duration + 30)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            logger.error(f"{camera_name}: ffmpeg timed out after {duration + 30}s, killed")
            return
        finally:
            feed_task.cancel()

        if proc.returncode != 0:
            logger.error(
                f"{camera_name}: ffmpeg exited {proc.returncode}: "
                f"{stderr.decode(errors='replace')[-2000:]}"
            )
            if output_path.exists() and output_path.stat().st_size == 0:
                output_path.unlink()
            return

        if not output_path.exists() or output_path.stat().st_size == 0:
            logger.error(f"{camera_name}: recording produced an empty file -- failing loudly instead of leaving it on disk")
            if output_path.exists():
                output_path.unlink()
            return

        logger.info(f"{camera_name}: saved {output_path} ({output_path.stat().st_size} bytes)")

    except Exception:
        logger.exception(f"{camera_name}: recording failed")
    finally:
        if stream is not None:
            stream.stop()


async def motion_daemon_loop(controller, output_dir, duration, poll_interval, stop_event):
    """Poll for new motion clips and trigger a recording per camera."""
    seen_video_ids = set()
    try:
        videos = await controller.blink.get_videos_metadata(since="2020-01-01")
        seen_video_ids = {v.get("id") for v in videos if v.get("id")}
        logger.info(f"Initialized with {len(seen_video_ids)} existing clips as baseline")
    except Exception:
        logger.exception("Failed to initialize baseline video state")

    in_progress = set()
    recording_tasks = set()

    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
            break
        except asyncio.TimeoutError:
            pass

        try:
            # force=True: we -- not blinkpy's internal throttle -- are the
            # ones enforcing the minimum interval, via the sleep above.
            await controller.blink.refresh(force=True)
            videos = await controller.blink.get_videos_metadata(since="2020-01-01")
            current_ids = {v.get("id") for v in videos if v.get("id")}
            new_ids = current_ids - seen_video_ids
            seen_video_ids = current_ids

            if not new_ids:
                continue

            triggered = {
                video.get("device_name", "unknown")
                for video in videos
                if video.get("id") in new_ids
            }

            cameras = controller.get_cameras()
            for camera_name in triggered:
                if camera_name in in_progress:
                    logger.info(f"{camera_name}: motion detected but a recording is already in progress, skipping")
                    continue

                since_stream = time.time() - get_last_stream_time()
                if since_stream < STREAM_COOLDOWN:
                    logger.info(
                        f"{camera_name}: motion detected but skipping -- a stream started "
                        f"{int(since_stream)}s ago (cooldown {STREAM_COOLDOWN}s)"
                    )
                    continue

                camera = cameras.get(camera_name) or next(
                    (c for c in cameras.values() if c.name == camera_name), None
                )
                if camera is None:
                    logger.warning(f"Motion detected for unknown camera '{camera_name}', skipping")
                    continue

                logger.info(f"Motion detected: {camera_name}")

                async def run_and_release(cam=camera, name=camera_name):
                    in_progress.add(name)
                    try:
                        await record_motion_clip(cam, name, output_dir, duration)
                    finally:
                        in_progress.discard(name)

                task = asyncio.create_task(run_and_release())
                recording_tasks.add(task)
                task.add_done_callback(recording_tasks.discard)

        except Exception:
            logger.exception("Error in motion poll loop")

    if recording_tasks:
        logger.info(f"Waiting for {len(recording_tasks)} in-progress recording(s) to finish...")
        try:
            await asyncio.wait_for(
                asyncio.gather(*recording_tasks, return_exceptions=True),
                timeout=duration + 35,
            )
        except asyncio.TimeoutError:
            logger.warning("Timed out waiting for in-progress recordings during shutdown")


def parse_args():
    parser = argparse.ArgumentParser(description="Blink motion-triggered recording daemon")
    parser.add_argument("--poll-interval", type=int, default=None,
                         help=f"seconds between motion polls (default {DEFAULT_POLL_INTERVAL}, config key motion_daemon_poll_interval)")
    parser.add_argument("--record-duration", type=int, default=None,
                         help=f"seconds to record per motion event (default {DEFAULT_RECORD_DURATION}, config key motion_daemon_record_duration)")
    parser.add_argument("--output-dir", type=str, default=None,
                         help=f"directory to save recordings (default {DEFAULT_OUTPUT_DIR}, config key motion_daemon_output_dir)")
    return parser.parse_args()


async def main():
    setup_logging()
    args = parse_args()
    config = load_config() or {}

    poll_interval = args.poll_interval or config.get("motion_daemon_poll_interval", DEFAULT_POLL_INTERVAL)
    record_duration = args.record_duration or config.get("motion_daemon_record_duration", DEFAULT_RECORD_DURATION)
    output_dir = Path(
        args.output_dir or config.get("motion_daemon_output_dir", str(DEFAULT_OUTPUT_DIR))
    ).expanduser()

    logger.info(
        f"Starting blink-motion-daemon: poll_interval={poll_interval}s "
        f"record_duration={record_duration}s output_dir={output_dir}"
    )

    controller = BlinkController()
    connected = await controller.connect()
    if not connected:
        logger.error(f"Failed to connect: {controller.last_error}")
        await controller.disconnect()
        sys.exit(1)

    controller.blink.refresh_rate = poll_interval

    cameras = controller.get_cameras()
    logger.info(f"Connected. Monitoring {len(cameras)} camera(s): {', '.join(cameras.keys())}")

    stop_event = asyncio.Event()

    def handle_signal(signum, frame):
        logger.info(f"Received signal {signum}, shutting down")
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        await motion_daemon_loop(controller, output_dir, record_duration, poll_interval, stop_event)
    finally:
        await controller.disconnect()
        logger.info("blink-motion-daemon stopped")


if __name__ == "__main__":
    asyncio.run(main())
