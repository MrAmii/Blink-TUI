"""UI components for Blink TUI.

Curses-based user interface modules:
- widgets: Reusable UI primitives (boxes, buttons, dialogs)
- camera_list: Camera selection view
- feed_view: Live camera feed display
- clips_view: Clip browser with thumbnails
- login: Authentication screen
"""

from .widgets import draw_box, draw_button, show_confirm_dialog
from .camera_list import draw_camera_list, get_button_positions
from .feed_view import run_feed_view, draw_feed_view, launch_live_stream
from .clips_view import run_clips_view, draw_clips_list
from .login import run_login_screen, draw_login_screen

__all__ = [
    'draw_box',
    'draw_button',
    'show_confirm_dialog',
    'draw_camera_list',
    'get_button_positions',
    'run_feed_view',
    'draw_feed_view',
    'launch_live_stream',
    'run_clips_view',
    'draw_clips_list',
    'run_login_screen',
    'draw_login_screen',
]
