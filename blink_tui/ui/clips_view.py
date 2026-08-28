"""Clips browser view.

Motion clip management with:
- Scrollable clip list with thumbnails
- Click-to-play via mpv
- Clip sync from Blink servers
- Save clips to custom directory
- Livestream launch for clip's camera
"""

import asyncio
import curses
import os
import sys
from pathlib import Path

from .widgets import draw_box
from .camera_list import get_button_positions
from .feed_view import launch_live_stream
from ..config import get_camera_nickname, get_clip_save_directory, set_clip_save_directory
from ..clips import get_local_clips, sync_clips
from ..graphics import send_kitty_graphics


def draw_clips_list(stdscr, clips, selected_index, scroll_offset):
    """Draw the clips list UI with thumbnails."""
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        title = "═══ MOTION CLIPS ═══"
        stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

        content_top = 3
        content_bottom = h - 3
        visible_rows = content_bottom - content_top
        row_height = 12
        visible_count = max(1, visible_rows // row_height)

        box_width = min(w - 4, 60)
        box_left = w // 2 - box_width // 2

        for i in range(visible_count):
            clip_idx = scroll_offset + i
            if clip_idx >= len(clips):
                break

            clip = clips[clip_idx]
            y = content_top + (i * row_height)
            selected = (clip_idx == selected_index)

            camera = clip.get('camera', 'Unknown')
            timestamp = clip['timestamp_display']
            header = f" {camera} ─ {timestamp} "

            attr = curses.A_BOLD if selected else curses.A_NORMAL
            top_line = "╭─" + header + "─" * (box_width - len(header) - 3) + "╮"
            stdscr.addstr(y, box_left, top_line[:box_width], attr)

            for row in range(1, row_height - 1):
                if y + row < content_bottom:
                    stdscr.addstr(y + row, box_left, "│", attr)
                    stdscr.addstr(y + row, box_left + box_width - 1, "│", attr)

            if y + row_height - 1 < content_bottom:
                bottom_line = "╰" + "─" * (box_width - 2) + "╯"
                stdscr.addstr(y + row_height - 1, box_left, bottom_line[:box_width], attr)

            if selected:
                stdscr.addstr(y, box_left + box_width + 1, "◀", curses.A_BOLD)

        if len(clips) > visible_count:
            scroll_pct = scroll_offset / max(1, len(clips) - visible_count)
            indicator_y = content_top + int(scroll_pct * (visible_rows - 1))
            stdscr.addstr(indicator_y, w - 2, "█")
            count_text = f"{selected_index + 1}/{len(clips)}"
            stdscr.addstr(2, w - len(count_text) - 2, count_text, curses.A_DIM)

        buttons = [("s:Save", 's'), ("l:Live", 'l'), ("c:Sync", 'c'), ("q:Back", 'q')]
        button_strs = [f"╭{'─'*(len(b[0])+2)}╮" for b in buttons]
        button_labels = [f"│ {b[0]} │" for b in buttons]
        button_bottoms = [f"╰{'─'*(len(b[0])+2)}╯" for b in buttons]

        total_width = sum(len(s) for s in button_strs) + (len(buttons) - 1) * 2
        start_x = w // 2 - total_width // 2

        current_x = start_x
        for top, mid, bot in zip(button_strs, button_labels, button_bottoms):
            stdscr.addstr(h - 5, current_x, top)
            stdscr.addstr(h - 4, current_x, mid)
            stdscr.addstr(h - 3, current_x, bot)
            current_x += len(top) + 2

        save_dir = get_clip_save_directory()
        if save_dir:
            dir_display = save_dir if len(save_dir) <= 30 else "..." + save_dir[-27:]
            hints = f"↑/↓:Navigate | Enter:Play | S:Set dir | Save→{dir_display}"
        else:
            hints = "↑/↓:Navigate | Enter:Play | S:Set save directory"
        if len(hints) > w - 4:
            hints = hints[:w - 7] + "..."
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)

        stdscr.refresh()
    except curses.error:
        pass


def get_clips_button_positions(stdscr):
    """Calculate button positions for clips view click detection."""
    return get_button_positions(stdscr, buttons=[("s:Save", 's'), ("l:Live", 'l'), ("c:Sync", 'c'), ("q:Back", 'q')])


def display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count):
    """Display thumbnails for visible clips using Kitty graphics."""
    h, w = stdscr.getmaxyx()
    content_top = 3
    row_height = 12

    box_width = min(w - 4, 60)
    box_left = w // 2 - box_width // 2
    thumb_cols = 28
    thumb_col = box_left + (box_width - thumb_cols) // 2

    sys.stdout.write('\033_Ga=d\033\\')
    sys.stdout.flush()

    for i in range(visible_count):
        clip_idx = scroll_offset + i
        if clip_idx >= len(clips):
            break

        clip = clips[clip_idx]
        thumb_path = clip.get('thumbnail_path')

        if thumb_path and Path(thumb_path).exists():
            y = content_top + (i * row_height) + 2

            try:
                with open(thumb_path, 'rb') as f:
                    thumb_bytes = f.read()

                sys.stdout.write(f'\033[{y + 1};{thumb_col + 1}H')
                sys.stdout.flush()
                send_kitty_graphics(thumb_bytes, max_width=240, max_height=180)
            except Exception:
                pass


async def run_clips_view(stdscr, controller):
    """Run the clips list view."""
    clips = get_local_clips()
    selected_index = 0
    scroll_offset = 0

    h, w = stdscr.getmaxyx()
    content_top = 3
    content_bottom = h - 3
    visible_rows = content_bottom - content_top
    row_height = 12
    visible_count = max(1, visible_rows // row_height)

    if not clips:
        def draw_empty_clips():
            stdscr.clear()
            title = "═══ MOTION CLIPS ═══"
            stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

            msg = "No clips downloaded."
            hint = "Click Sync or press 'c' to sync clips from Blink."
            stdscr.addstr(h // 2, w // 2 - len(msg) // 2, msg, curses.A_DIM)
            stdscr.addstr(h // 2 + 1, w // 2 - len(hint) // 2, hint, curses.A_DIM)

            buttons = [("c:Sync", 'c'), ("q:Back", 'q')]
            button_strs = [f"╭{'─'*(len(b[0])+2)}╮" for b in buttons]
            button_labels = [f"│ {b[0]} │" for b in buttons]
            button_bottoms = [f"╰{'─'*(len(b[0])+2)}╯" for b in buttons]
            total_width = sum(len(s) for s in button_strs) + (len(buttons) - 1) * 2
            start_x = w // 2 - total_width // 2
            current_x = start_x
            for top, mid, bot in zip(button_strs, button_labels, button_bottoms):
                stdscr.addstr(h - 5, current_x, top)
                stdscr.addstr(h - 4, current_x, mid)
                stdscr.addstr(h - 3, current_x, bot)
                current_x += len(top) + 2
            hints = "↑/↓/Scroll:Navigate | Enter/Click:Select"
            stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)
            stdscr.refresh()

        draw_empty_clips()

        while True:
            key = stdscr.getch()
            if key == ord('q') or key == 27:
                return True
            elif key == ord('c'):
                await sync_clips(controller.blink, stdscr)
                clips = get_local_clips()
                if clips:
                    break
                else:
                    draw_empty_clips()
            elif key == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                    if bstate & curses.BUTTON1_CLICKED:
                        button_positions = get_clips_button_positions(stdscr)
                        for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                            if y_start <= my <= y_end and x_start <= mx < x_end:
                                if btn_key == 'q':
                                    return True
                                elif btn_key == 'c':
                                    await sync_clips(controller.blink, stdscr)
                                    clips = get_local_clips()
                                    if clips:
                                        break
                                    else:
                                        draw_empty_clips()
                                break
                except curses.error:
                    pass
            await asyncio.sleep(0.1)
            if clips:
                break

    draw_clips_list(stdscr, clips, selected_index, scroll_offset)
    display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

    while True:
        key = stdscr.getch()

        if key == ord('q') or key == 27:
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            return True

        elif key == curses.KEY_UP or key == ord('k'):
            if selected_index > 0:
                selected_index -= 1
                if selected_index < scroll_offset:
                    scroll_offset = selected_index
                draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == curses.KEY_DOWN or key == ord('j'):
            if selected_index < len(clips) - 1:
                selected_index += 1
                if selected_index >= scroll_offset + visible_count:
                    scroll_offset = selected_index - visible_count + 1
                draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('\n') or key == 10:
            if clips:
                clip_path = clips[selected_index]['path']
                stdscr.addstr(h - 1, 2, "Playing clip...".ljust(w - 4), curses.A_DIM)
                stdscr.refresh()

                import subprocess
                subprocess.Popen(
                    ['mpv', '--force-window=immediate', str(clip_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )

        elif key == ord('c'):
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            await sync_clips(controller.blink, stdscr)
            await asyncio.sleep(1.5)
            clips = get_local_clips()
            selected_index = min(selected_index, max(0, len(clips) - 1))
            scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('l'):
            if clips:
                clip = clips[selected_index]
                clip_camera = clip.get('camera', '')
                cameras = controller.get_cameras()
                camera = None
                camera_name = None
                for name, cam in cameras.items():
                    nickname = get_camera_nickname(name)
                    if nickname == clip_camera or name == clip_camera or cam.name == clip_camera:
                        camera = cam
                        camera_name = name
                        break

                if camera:
                    stdscr.addstr(h - 1, w // 2 - 15, f"Launching live: {clip_camera}...".ljust(40), curses.A_DIM)
                    stdscr.refresh()
                    await launch_live_stream(camera, camera_name)
                    await asyncio.sleep(1)
                    draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                    display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                else:
                    stdscr.addstr(h - 1, w // 2 - 15, f"Camera not found: {clip_camera}".ljust(40), curses.A_DIM)
                    stdscr.refresh()

        elif key == ord('s'):
            if clips:
                save_dir = get_clip_save_directory()
                if not save_dir:
                    home_dir = str(Path.home())
                    prompt = f"Save directory (e.g. {home_dir}/clips): "
                    stdscr.addstr(h - 1, 2, prompt[:w-4].ljust(w - 4))
                    stdscr.refresh()
                    curses.echo()
                    curses.curs_set(1)
                    stdscr.timeout(-1)
                    try:
                        input_bytes = stdscr.getstr(h - 1, min(len(prompt) + 2, w - 50), 200)
                        save_dir = input_bytes.decode('utf-8').strip()
                        if save_dir:
                            save_dir = os.path.expanduser(save_dir)
                            save_dir = os.path.abspath(save_dir)
                            set_clip_save_directory(save_dir)
                    finally:
                        curses.noecho()
                        curses.curs_set(0)
                        stdscr.timeout(100)

                if save_dir:
                    clip = clips[selected_index]
                    clip_path = Path(clip['path'])
                    try:
                        os.makedirs(save_dir, exist_ok=True)
                        dest_path = Path(save_dir) / clip_path.name
                        import shutil
                        shutil.copy2(clip_path, dest_path)
                        stdscr.addstr(h - 1, 2, f"Saved to {dest_path.name}".ljust(w - 4), curses.A_DIM)
                    except Exception as e:
                        stdscr.addstr(h - 1, 2, f"Error: {e}"[:w-4].ljust(w - 4), curses.A_DIM)
                    stdscr.refresh()
                    await asyncio.sleep(1.5)
                draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('S'):
            current_dir = get_clip_save_directory()
            home_dir = str(Path.home())
            if current_dir:
                prompt = f"Save directory [{current_dir}]: "
            else:
                prompt = f"Save directory (e.g. {home_dir}/clips): "
            stdscr.addstr(h - 1, 2, prompt[:w-4].ljust(w - 4))
            stdscr.refresh()
            curses.echo()
            curses.curs_set(1)
            stdscr.timeout(-1)
            try:
                input_bytes = stdscr.getstr(h - 1, min(len(prompt) + 2, w - 50), 200)
                new_dir = input_bytes.decode('utf-8').strip()
                if new_dir:
                    new_dir = os.path.expanduser(new_dir)
                    new_dir = os.path.abspath(new_dir)
                    set_clip_save_directory(new_dir)
                    stdscr.addstr(h - 1, 2, f"Save directory set to: {new_dir}"[:w-4].ljust(w - 4), curses.A_DIM)
                else:
                    stdscr.addstr(h - 1, 2, "Directory unchanged".ljust(w - 4), curses.A_DIM)
            finally:
                curses.noecho()
                curses.curs_set(0)
                stdscr.timeout(100)
            stdscr.refresh()
            await asyncio.sleep(1)
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == curses.KEY_RESIZE:
            h, w = stdscr.getmaxyx()
            content_top = 3
            content_bottom = h - 3
            visible_rows = content_bottom - content_top
            visible_count = max(1, visible_rows // row_height)
            scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == curses.KEY_MOUSE:
            try:
                _, mx, my, _, bstate = curses.getmouse()
                if bstate & curses.BUTTON4_PRESSED:
                    if selected_index > 0:
                        selected_index -= 1
                        if selected_index < scroll_offset:
                            scroll_offset = selected_index
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                elif bstate & curses.BUTTON5_PRESSED:
                    if selected_index < len(clips) - 1:
                        selected_index += 1
                        if selected_index >= scroll_offset + visible_count:
                            scroll_offset = selected_index - visible_count + 1
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                elif bstate & curses.BUTTON1_CLICKED:
                    button_positions = get_clips_button_positions(stdscr)
                    button_clicked = None
                    for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                        if y_start <= my <= y_end and x_start <= mx < x_end:
                            button_clicked = btn_key
                            break

                    if button_clicked == 'q':
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        return True
                    elif button_clicked == 'c':
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        await sync_clips(controller.blink, stdscr)
                        await asyncio.sleep(1.5)
                        clips = get_local_clips()
                        selected_index = min(selected_index, max(0, len(clips) - 1))
                        scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                    elif button_clicked is None:
                        box_width = min(w - 4, 60)
                        box_left = w // 2 - box_width // 2
                        box_right = box_left + box_width

                        if box_left <= mx < box_right:
                            clicked_row = (my - content_top) // row_height
                            clicked_index = scroll_offset + clicked_row
                            if 0 <= clicked_index < len(clips):
                                selected_index = clicked_index
                                clip_path = clips[selected_index]['path']
                                import subprocess
                                subprocess.Popen(
                                    ['mpv', '--force-window=immediate', str(clip_path)],
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL
                                )
                            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
            except curses.error:
                pass

        await asyncio.sleep(0.1)
