"""Reusable UI widget primitives.

Provides curses-based drawing functions:
- draw_box: Rounded Unicode box borders
- draw_button: Interactive button with selection state
- show_confirm_dialog: Yes/No confirmation modal
"""

import curses
import sys


def draw_box(stdscr, y, x, height, width, title=""):
    """Draw a rounded box with optional title."""
    try:
        # Top border with rounded corners
        stdscr.addstr(y, x, "╭" + "─" * (width - 2) + "╮")
        # Sides
        for i in range(1, height - 1):
            stdscr.addstr(y + i, x, "│" + " " * (width - 2) + "│")
        # Bottom border with rounded corners
        stdscr.addstr(y + height - 1, x, "╰" + "─" * (width - 2) + "╯")
        # Title
        if title:
            stdscr.addstr(y, x + 2, f" {title} ", curses.A_BOLD)
    except curses.error:
        pass


def draw_button(stdscr, y, x, width, text, selected=False):
    """Draw a rounded button."""
    try:
        attr = curses.A_REVERSE if selected else curses.A_NORMAL
        padding = (width - len(text)) // 2
        button_text = " " * padding + text + " " * (width - len(text) - padding)
        # Rounded corners for buttons
        stdscr.addstr(y, x, "╭" + "─" * (width - 2) + "╮")
        stdscr.addstr(y + 1, x, "│" + button_text[1:-1] + "│", attr)
        stdscr.addstr(y + 2, x, "╰" + "─" * (width - 2) + "╯")
    except curses.error:
        pass


def show_confirm_dialog(stdscr, message):
    """Show a yes/no confirmation dialog centered on screen.

    Args:
        stdscr: curses window
        message: Message to display in the dialog

    Returns:
        True if user pressed 'y', False if 'n' or Escape
    """
    # Clear any Kitty graphics so dialog is visible
    sys.stdout.write('\033_Ga=d\033\\')
    sys.stdout.flush()

    h, w = stdscr.getmaxyx()

    # Clear screen and redraw dialog
    stdscr.clear()

    # Calculate dialog dimensions
    box_width = len(message) + 8
    box_height = 5
    box_x = w // 2 - box_width // 2
    box_y = h // 2 - box_height // 2

    # Draw dialog box
    draw_box(stdscr, box_y, box_x, box_height, box_width)
    stdscr.addstr(box_y + 1, box_x + 4, message, curses.A_BOLD)
    stdscr.addstr(box_y + 3, box_x + 4, "y:Yes    n:No")
    stdscr.refresh()

    # Wait for response (blocking)
    stdscr.timeout(-1)
    while True:
        key = stdscr.getch()
        if key == ord('y') or key == ord('Y'):
            stdscr.timeout(100)
            return True
        elif key == ord('n') or key == ord('N') or key == 27:  # n or Escape
            stdscr.timeout(100)
            return False
