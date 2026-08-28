"""Camera feed view with live streaming.

Main camera viewing screen with:
- Snapshot display via Kitty graphics
- Manual and auto-refresh
- Live stream launch via mpv
- Camera rename functionality
- Arm/disarm controls
"""

import asyncio
import curses
import logging
import sys
import time
from datetime import datetime

from .widgets import show_confirm_dialog
from .camera_list import get_button_positions
from ..config import (
    CLIPS_DIR, LOG_DIR,
    get_camera_nickname, set_camera_nickname,
    set_last_stream_time,
)
from ..graphics import display_image

logger = logging.getLogger(__name__)


def draw_feed_view(stdscr, camera_name, status_msg="", image_displayed=False, auto_refresh=False, is_armed=False):
    """Draw the camera feed view UI."""
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        title = f"═══ {camera_name.upper()} ═══"
        if auto_refresh:
            title += " [AUTO]"
        stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

        if status_msg:
            stdscr.addstr(3, w // 2 - len(status_msg) // 2, status_msg, curses.A_DIM)

        if not image_displayed:
            img_area_y = h // 2 - 2
            placeholder = "[ No image loaded ]"
            stdscr.addstr(img_area_y, w // 2 - len(placeholder) // 2, placeholder, curses.A_DIM)
            hint = "Press 'r' to refresh"
            stdscr.addstr(img_area_y + 2, w // 2 - len(hint) // 2, hint, curses.A_DIM)

        buttons = [("q:Back", 'q'), ("r:Refresh", 'r'), ("a:Auto", 'a'), ("l:Live", 'l'), ("d:Arm", 'd'), ("n:Rename", 'n')]
        button_strs = [f"╭{'─'*(len(b[0])+2)}╮" for b in buttons]
        button_labels = [f"│ {b[0]} │" for b in buttons]
        button_bottoms = [f"╰{'─'*(len(b[0])+2)}╯" for b in buttons]

        total_width = sum(len(s) for s in button_strs) + (len(buttons) - 1) * 2
        start_x = w // 2 - total_width // 2

        current_x = start_x
        for i, (top, mid, bot) in enumerate(zip(button_strs, button_labels, button_bottoms)):
            if buttons[i][1] == 'd' and is_armed:
                top = top[:-1] + "●"
            stdscr.addstr(h - 5, current_x, top)
            stdscr.addstr(h - 4, current_x, mid)
            stdscr.addstr(h - 3, current_x, bot)
            current_x += len(top) + 2

        hints = "Enter/Click:Action"
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)
        stdscr.refresh()
    except curses.error:
        pass


def get_feed_button_positions(stdscr):
    """Calculate button positions for feed view click detection."""
    return get_button_positions(stdscr, buttons=[("q:Back", 'q'), ("r:Refresh", 'r'), ("a:Auto", 'a'), ("l:Live", 'l'), ("d:Arm", 'd'), ("n:Rename", 'n')])


def update_status_line(stdscr, status_msg):
    """Update just the status line without clearing the screen/image."""
    try:
        h, w = stdscr.getmaxyx()
        stdscr.addstr(3, 0, " " * w)
        stdscr.addstr(3, w // 2 - len(status_msg) // 2, status_msg, curses.A_DIM)
        stdscr.refresh()
    except curses.error:
        pass


async def launch_live_stream(camera, camera_name=None):
    """Launch live stream in mpv via local relay server, with automatic recording."""
    import subprocess

    set_last_stream_time()

    try:
        logger.info(f"Launching live stream for camera: {camera.name}")
        stream = await camera.init_livestream()
        await stream.start()
        local_url = stream.url
        logger.info(f"Local relay server started at: {local_url}")

        async def feed_stream():
            try:
                await stream.feed()
            except Exception as e:
                logger.error(f"Stream feed error: {e}")

        asyncio.create_task(feed_stream())
        await asyncio.sleep(0.5)

        output_path = None
        if camera_name:
            CLIPS_DIR.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y-%m-%dt%H-%M-%S")
            display_name = get_camera_nickname(camera_name)
            safe_name = display_name.lower().replace(' ', '-').replace('_', '-')
            output_filename = f"{safe_name}-{timestamp}-live.mp4"
            output_path = CLIPS_DIR / output_filename

        mpv_log = LOG_DIR / "mpv.log"
        if output_path:
            cmd = (
                f'ffmpeg -i {local_url} -c copy -t 300 '
                f'-f tee -map 0:v -map 0:a? '
                f'"[f=mp4]{output_path}|[f=mpegts]pipe:1" 2>/dev/null | '
                f'mpv --title="Blink Live" --force-window=immediate '
                f'--keep-open=yes --cache=yes -'
            )
        else:
            cmd = (
                f'ffmpeg -i {local_url} -c copy -f mpegts - 2>/dev/null | '
                f'mpv --title="Blink Live" --force-window=immediate '
                f'--keep-open=yes --cache=yes -'
            )

        with open(mpv_log, 'a') as log_file:
            subprocess.Popen(cmd, shell=True, stdout=log_file, stderr=log_file)

        return True
    except Exception as e:
        logger.exception(f"Failed to launch live stream: {e}")
        return False


async def refresh_camera_snapshot(stdscr, controller, camera, camera_name):
    """Request new snapshot from camera with countdown animation."""
    try:
        update_status_line(stdscr, "Requesting new snapshot...")
        await camera.snap_picture()

        for i in range(2, 0, -1):
            update_status_line(stdscr, f"Waiting for camera... {i}s")
            await asyncio.sleep(1)

        update_status_line(stdscr, "Fetching image...")
        await controller.blink.refresh()
        return camera.image_from_cache
    except Exception:
        return None


async def run_feed_view(stdscr, controller, camera_name, camera):
    """Run the camera feed view."""
    image_bytes = None
    last_refresh_time = 0
    auto_refresh_interval = 60
    min_manual_interval = 10
    auto_refresh = False
    image_displayed = False
    display_name = get_camera_nickname(camera_name)

    sync_module = None
    for sync in controller.blink.sync.values():
        if hasattr(camera, 'sync_module') and camera.sync_module == sync.name:
            sync_module = sync
            break
        elif hasattr(camera, 'network_id') and hasattr(sync, 'network_id') and camera.network_id == sync.network_id:
            sync_module = sync
            break
    if sync_module is None and controller.blink.sync:
        sync_module = list(controller.blink.sync.values())[0]

    def get_initial_arm_state():
        if not sync_module:
            return False
        networks = controller.blink.homescreen.get('networks', [])
        try:
            for net in networks:
                if net.get('id') == sync_module.network_id:
                    return net.get('armed', False)
            if len(networks) == 1:
                return networks[0].get('armed', False)
        except Exception:
            pass
        try:
            return sync_module.network_info.get("network", {}).get("armed", False)
        except Exception:
            pass
        return False

    is_armed = get_initial_arm_state()

    draw_feed_view(stdscr, display_name, "Loading fresh snapshot...", False, auto_refresh, is_armed)
    image_bytes = await refresh_camera_snapshot(stdscr, controller, camera, camera_name)

    if image_bytes:
        last_refresh_time = time.time()
        timestamp = datetime.now().strftime("%H:%M:%S")
        draw_feed_view(stdscr, display_name, f"Loaded at {timestamp}", True, auto_refresh, is_armed)
        success, fallback_path = display_image(stdscr, image_bytes)
        if success:
            image_displayed = True
        elif fallback_path:
            draw_feed_view(stdscr, display_name, f"Saved: {fallback_path} ({timestamp})", False, auto_refresh, is_armed)
    else:
        draw_feed_view(stdscr, display_name, "No image available - press 'r' to refresh", False, auto_refresh, is_armed)

    while True:
        if auto_refresh and last_refresh_time > 0:
            elapsed = time.time() - last_refresh_time
            if elapsed >= auto_refresh_interval:
                image_bytes = await refresh_camera_snapshot(stdscr, controller, camera, camera_name)
                if image_bytes:
                    last_refresh_time = time.time()
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    draw_feed_view(stdscr, display_name, f"Auto-refresh at {timestamp}", True, auto_refresh, is_armed)
                    success, _ = display_image(stdscr, image_bytes)
                    image_displayed = success

        key = stdscr.getch()

        if key == ord('q') or key == 27:
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            return True

        elif key == ord('a'):
            auto_refresh = not auto_refresh
            h, w = stdscr.getmaxyx()
            status = "Auto-refresh ON (60s)" if auto_refresh else "Auto-refresh OFF"
            title = f"═══ {display_name.upper()} ═══"
            if auto_refresh:
                title += " [AUTO]"
            stdscr.addstr(1, w // 2 - len(title) // 2, title.ljust(50), curses.A_BOLD)
            stdscr.addstr(3, w // 2 - len(status) // 2, status.ljust(40), curses.A_DIM)
            stdscr.refresh()

        elif key == ord('l'):
            h, w = stdscr.getmaxyx()
            stdscr.addstr(3, w // 2 - 15, "Launching live stream...".ljust(40), curses.A_DIM)
            stdscr.refresh()
            success = await launch_live_stream(camera, camera_name)
            msg = "Live stream recording to clips/" if success else "Failed to launch live stream"
            stdscr.addstr(3, w // 2 - 15, msg.ljust(40), curses.A_DIM)
            stdscr.refresh()

        elif key == ord('n'):
            h, w = stdscr.getmaxyx()
            prompt = "Enter nickname (empty to cancel): "
            stdscr.addstr(h - 2, 0, " " * w)
            stdscr.addstr(h - 2, 2, prompt)
            stdscr.refresh()
            curses.echo()
            curses.curs_set(1)
            try:
                stdscr.timeout(-1)
                nickname_bytes = stdscr.getstr(h - 2, 2 + len(prompt), 30)
                nickname = nickname_bytes.decode('utf-8').strip()
                if nickname:
                    set_camera_nickname(camera_name, nickname)
                    display_name = nickname
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    draw_feed_view(stdscr, display_name, f"Renamed to '{nickname}'", image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)
                else:
                    draw_feed_view(stdscr, display_name, "Rename cancelled", image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)
            finally:
                curses.noecho()
                curses.curs_set(0)
                stdscr.timeout(100)

        elif key == ord('d'):
            if sync_module:
                action = "Disarm" if is_armed else "Arm"
                if show_confirm_dialog(stdscr, f"{action} system?"):
                    h, w = stdscr.getmaxyx()
                    stdscr.addstr(3, w // 2 - 15, f"{action}ing system...".ljust(40), curses.A_DIM)
                    stdscr.refresh()
                    try:
                        new_state = not is_armed
                        await sync_module.async_arm(new_state)
                        is_armed = new_state
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        draw_feed_view(stdscr, display_name, f"{action}ed successfully", image_displayed, auto_refresh, is_armed)
                        if image_bytes and image_displayed:
                            display_image(stdscr, image_bytes)
                    except Exception as e:
                        logger.error(f"Failed to {action.lower()} system: {e}")
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        draw_feed_view(stdscr, display_name, f"Failed to {action.lower()}", image_displayed, auto_refresh, is_armed)
                        if image_bytes and image_displayed:
                            display_image(stdscr, image_bytes)
                else:
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    draw_feed_view(stdscr, display_name, "Cancelled", image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)

        elif key == curses.KEY_RESIZE:
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            timestamp = datetime.now().strftime("%H:%M:%S") if last_refresh_time > 0 else ""
            status = f"Last refresh: {timestamp}" if timestamp else ""
            draw_feed_view(stdscr, display_name, status, image_displayed, auto_refresh, is_armed)
            if image_bytes and image_displayed:
                display_image(stdscr, image_bytes)

        elif key == ord('r'):
            elapsed = time.time() - last_refresh_time
            if last_refresh_time > 0 and elapsed < min_manual_interval:
                remaining = int(min_manual_interval - elapsed)
                h, w = stdscr.getmaxyx()
                stdscr.addstr(3, w // 2 - 15, f"Wait {remaining}s before refreshing".ljust(40), curses.A_DIM)
                stdscr.refresh()
                continue

            image_bytes = await refresh_camera_snapshot(stdscr, controller, camera, camera_name)
            if image_bytes:
                last_refresh_time = time.time()
                timestamp = datetime.now().strftime("%H:%M:%S")
                sys.stdout.write('\033_Ga=d\033\\')
                sys.stdout.flush()
                draw_feed_view(stdscr, display_name, f"Refreshed at {timestamp}", True, auto_refresh, is_armed)
                success, fallback_path = display_image(stdscr, image_bytes)
                if success:
                    image_displayed = True
                elif fallback_path:
                    draw_feed_view(stdscr, display_name, f"Saved: {fallback_path} ({timestamp})", False, auto_refresh, is_armed)
            else:
                draw_feed_view(stdscr, display_name, "Refresh failed - press 'r' to try again", False, auto_refresh, is_armed)

        elif key == curses.KEY_MOUSE:
            try:
                _, mx, my, _, bstate = curses.getmouse()
                if bstate & curses.BUTTON1_CLICKED:
                    button_positions = get_feed_button_positions(stdscr)
                    for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                        if y_start <= my <= y_end and x_start <= mx < x_end:
                            if btn_key == 'q':
                                sys.stdout.write('\033_Ga=d\033\\')
                                sys.stdout.flush()
                                return True
                            # Mouse handlers for other buttons would go here
                            break
            except curses.error:
                pass

        await asyncio.sleep(0.1)
