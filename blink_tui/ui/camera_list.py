"""Camera list view.

Main menu showing all available cameras with:
- Navigation via arrow keys
- Mouse click support
- Motion alert toggle indicator
- Camera nickname display
"""

import curses

from .widgets import draw_box
from ..config import get_camera_nickname


def draw_camera_item(stdscr, y, x, width, camera_name, selected=False):
    """Draw a single camera item in the list."""
    try:
        attr = curses.A_REVERSE if selected else curses.A_NORMAL
        prefix = ">" if selected else " "
        # Truncate name if too long
        max_name_len = width - 4  # Account for prefix, space, and padding
        display_name = camera_name[:max_name_len] if len(camera_name) > max_name_len else camera_name
        text = f"{prefix} {display_name}"
        # Pad to width
        text = text.ljust(width)
        stdscr.addstr(y, x, text, attr)
    except curses.error:
        pass


def draw_camera_list(stdscr, cameras, selected_index, motion_enabled=True):
    """Draw the camera list UI."""
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        # Title with decorative borders and motion indicator
        title = "═══ BLINK CAMERAS ═══"
        stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

        # Motion alert indicator
        if motion_enabled:
            indicator = "[Motion Alerts ON]"
            stdscr.addstr(2, w // 2 - len(indicator) // 2, indicator, curses.A_DIM)

        # Camera list box
        box_width = min(40, w - 4)
        box_height = min(len(cameras) + 4, h - 6)
        box_x = w // 2 - box_width // 2
        box_y = 4 if motion_enabled else 3

        draw_box(stdscr, box_y, box_x, box_height, box_width, "CAMERAS")

        # List cameras
        camera_names = list(cameras.keys())
        for i, name in enumerate(camera_names):
            display_name = get_camera_nickname(name)
            draw_camera_item(
                stdscr,
                box_y + 2 + i,
                box_x + 2,
                box_width - 4,
                display_name,
                selected=(i == selected_index)
            )

        # Button bar with rounded boxes (key:Label format)
        buttons = [("l:Live", 'l'), ("m:Motion", 'm'), ("v:Clips", 'v'), ("q:Quit", 'q')]
        button_strs = [f"╭{'─'*(len(b[0])+2)}╮" for b in buttons]
        button_labels = [f"│ {b[0]} │" for b in buttons]
        button_bottoms = [f"╰{'─'*(len(b[0])+2)}╯" for b in buttons]

        # Calculate total width and starting position
        total_width = sum(len(s) for s in button_strs) + (len(buttons) - 1) * 2
        start_x = w // 2 - total_width // 2

        # Draw buttons (3 rows)
        current_x = start_x
        for i, (top, mid, bot) in enumerate(zip(button_strs, button_labels, button_bottoms)):
            stdscr.addstr(h - 5, current_x, top)
            stdscr.addstr(h - 4, current_x, mid)
            stdscr.addstr(h - 3, current_x, bot)
            current_x += len(top) + 2

        # Navigation hints
        hints = "↑/↓:Navigate | Enter:Select | L:Login"
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)

        stdscr.refresh()
    except curses.error:
        pass


def get_button_positions(stdscr, buttons=None):
    """Calculate button positions for click detection.

    Args:
        stdscr: curses window
        buttons: List of (label, key) tuples. Defaults to camera list buttons.

    Returns:
        List of (label, x_start, x_end, key, y_start, y_end) tuples
    """
    h, w = stdscr.getmaxyx()
    if buttons is None:
        buttons = [("l:Live", 'l'), ("m:Motion", 'm'), ("v:Clips", 'v'), ("q:Quit", 'q')]

    button_widths = [len(b[0]) + 4 for b in buttons]  # +4 for "│ " and " │"
    total_width = sum(button_widths) + (len(buttons) - 1) * 2
    start_x = w // 2 - total_width // 2

    positions = []
    current_x = start_x
    for (label, key), btn_width in zip(buttons, button_widths):
        # Button spans 3 rows (h-5 to h-3)
        positions.append((label, current_x, current_x + btn_width, key, h - 5, h - 3))
        current_x += btn_width + 2

    return positions
