#!/usr/bin/env python3
import asyncio
import base64
import curses
import json
import logging
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

# Setup logging to file for debugging
LOG_DIR = Path.home() / ".cache" / "blink"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "blink-control.log"
logging.basicConfig(
    filename=str(LOG_FILE),
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

from aiohttp import ClientSession
from blinkpy.blinkpy import Blink
from blinkpy.auth import Auth
from blinkpy.auth import BlinkTwoFARequiredError

try:
    from PIL import Image as PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from pixcat import Image as KittyImage
    HAS_PIXCAT = True
except ImportError:
    HAS_PIXCAT = False

CONFIG_DIR = Path.home() / ".config" / "blink"
CONFIG_FILE = CONFIG_DIR / "config.json"
CREDENTIALS_FILE = CONFIG_DIR / "credentials.json"
CACHE_DIR = Path.home() / ".cache" / "blink"
SNAPSHOT_FILE = CACHE_DIR / "snapshot.jpg"
CLIPS_DIR = CACHE_DIR / "clips"


def is_kitty_graphics_supported():
    """Check if terminal supports Kitty graphics protocol.

    Returns True if running directly in Kitty or Ghostty (not through tmux/screen).
    """
    import os

    # Check if we're in tmux/screen (these block graphics passthrough by default)
    term = os.environ.get("TERM", "")
    term_program = os.environ.get("TERM_PROGRAM", "")

    if "tmux" in term.lower() or "screen" in term.lower() or term_program == "tmux":
        # In tmux - check if passthrough might be enabled (TERM_PROGRAM would be the outer terminal)
        # For now, assume no passthrough - user can enable with: set -g allow-passthrough on
        return False

    # Kitty terminal - KITTY_WINDOW_ID is set when running directly
    if os.environ.get("KITTY_WINDOW_ID"):
        return True

    # Ghostty terminal - has GHOSTTY_RESOURCES_DIR when running directly
    if os.environ.get("GHOSTTY_RESOURCES_DIR"):
        return True

    # Check TERM for kitty or xterm-kitty
    if "kitty" in term.lower():
        return True

    return False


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


def send_kitty_graphics(image_bytes, max_width=None, max_height=None):
    """Send image using Kitty graphics protocol with direct transmission.

    Uses base64 direct transmission (t=d) which works better with Ghostty.
    Scales image to fit within max_width and max_height while preserving aspect ratio.

    Args:
        image_bytes: PNG/JPG image data
        max_width: Max width in pixels (optional)
        max_height: Max height in pixels (optional)

    Returns:
        True if sent successfully
    """
    try:
        # Resize image to fit within bounds while preserving aspect ratio
        if HAS_PIL and (max_width or max_height):
            img = PILImage.open(BytesIO(image_bytes))
            orig_width, orig_height = img.width, img.height

            # Calculate scale ratios
            width_ratio = max_width / orig_width if max_width else float('inf')
            height_ratio = max_height / orig_height if max_height else float('inf')

            # Use the smaller ratio to ensure image fits within both constraints
            ratio = min(width_ratio, height_ratio)

            if ratio < 1.0:  # Only scale down, never up
                new_size = (int(orig_width * ratio), int(orig_height * ratio))
                img = img.resize(new_size, PILImage.Resampling.LANCZOS)

            # Convert to PNG for transmission
            buf = BytesIO()
            img.save(buf, format='PNG')
            image_bytes = buf.getvalue()

        # Base64 encode the image
        b64_data = base64.standard_b64encode(image_bytes).decode('ascii')

        # Send in chunks (max 4096 bytes per chunk)
        chunk_size = 4096
        chunks = [b64_data[i:i+chunk_size] for i in range(0, len(b64_data), chunk_size)]

        # Write directly to stdout (not through curses)
        import sys

        for i, chunk in enumerate(chunks):
            is_last = (i == len(chunks) - 1)
            m = 0 if is_last else 1

            if i == 0:
                # First chunk: include format and action
                # f=100 means PNG, a=T means transmit and display
                cmd = f'\033_Gf=100,a=T,m={m};{chunk}\033\\'
            else:
                # Continuation chunks
                cmd = f'\033_Gm={m};{chunk}\033\\'

            sys.stdout.write(cmd)

        sys.stdout.flush()
        return True
    except Exception:
        return False


def display_image(stdscr, image_bytes, row=None, col=None, max_cols=None, max_rows=None):
    """Display image using Kitty graphics protocol, centered both horizontally and vertically.

    If not in supported terminal, saves image to cache file as fallback.

    Args:
        stdscr: curses window
        image_bytes: Image data as bytes (JPG/PNG)
        row: Terminal row to position image (default: vertically centered in content area)
        col: Terminal column (default: horizontally centered)
        max_cols: Maximum width in terminal columns (default: 70% of terminal width)
        max_rows: Maximum height in terminal rows (default: available content area)

    Returns:
        Tuple (success: bool, fallback_path: str or None)
        - (True, None) if displayed via Kitty graphics
        - (False, path) if saved to file as fallback
        - (False, None) if failed entirely
    """
    # Check if we can use Kitty graphics
    if not is_kitty_graphics_supported():
        # Fallback: save to cache file
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with open(SNAPSHOT_FILE, 'wb') as f:
                f.write(image_bytes)
            return (False, str(SNAPSHOT_FILE))
        except Exception:
            return (False, None)

    try:
        h, w = stdscr.getmaxyx()

        # Pixels per terminal cell (typical for modern terminals)
        pixels_per_col = 10
        pixels_per_row = 20  # Terminal cells are typically taller than wide

        # Content area: between status line (row 4) and instructions (row h-3)
        content_top = 5
        content_bottom = h - 3
        available_rows = content_bottom - content_top

        # Calculate max pixel dimensions
        if max_cols is None:
            max_cols = int(w * 0.7)
        max_pixel_width = max_cols * pixels_per_col

        if max_rows is None:
            max_rows = int(available_rows * 0.9)
        max_pixel_height = max_rows * pixels_per_row

        # Calculate image dimensions after scaling
        if HAS_PIL:
            img = PILImage.open(BytesIO(image_bytes))
            orig_width, orig_height = img.width, img.height

            # Scale to fit within both width and height constraints
            width_ratio = max_pixel_width / orig_width
            height_ratio = max_pixel_height / orig_height
            ratio = min(width_ratio, height_ratio)

            scaled_width = int(orig_width * ratio)
            scaled_height = int(orig_height * ratio)

            # Convert pixel dimensions to terminal cells
            img_cols = scaled_width // pixels_per_col
            img_rows = scaled_height // pixels_per_row
        else:
            img_cols = max_cols
            img_rows = max_rows

        # Center horizontally if col not specified
        if col is None:
            col = max(0, (w - img_cols) // 2)

        # Center vertically in content area if row not specified
        if row is None:
            row = content_top + max(0, (available_rows - img_rows) // 2)

        # Move cursor to position
        stdscr.move(row, col)
        stdscr.refresh()

        # Use direct Kitty graphics transmission with both width and height constraints
        success = send_kitty_graphics(image_bytes, max_pixel_width, max_pixel_height)

        if success:
            return (True, None)
        else:
            raise Exception("Graphics transmission failed")

    except Exception:
        # Fallback on error: save to cache
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with open(SNAPSHOT_FILE, 'wb') as f:
                f.write(image_bytes)
            return (False, str(SNAPSHOT_FILE))
        except Exception:
            return (False, None)


def clear_image_area(stdscr, row, col, width, height):
    """Clear a rectangular area of the terminal.

    Args:
        stdscr: curses window
        row: Starting row
        col: Starting column
        width: Width in columns
        height: Height in rows
    """
    try:
        blank_line = " " * width
        for i in range(height):
            if row + i < stdscr.getmaxyx()[0]:
                stdscr.addstr(row + i, col, blank_line)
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


def load_config():
    """Load Blink credentials from config file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    if not CONFIG_FILE.exists():
        return None

    try:
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return None


def save_config(config: dict):
    """Save Blink credentials to config file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)


def get_camera_nickname(camera_id: str) -> str:
    """Get nickname for camera, returns camera_id if no nickname set."""
    config = load_config()
    if config is None:
        return camera_id
    nicknames = config.get("nicknames", {})
    return nicknames.get(camera_id, camera_id)


def set_camera_nickname(camera_id: str, nickname: str):
    """Save nickname for camera to config file."""
    config = load_config()
    if config is None:
        config = {}
    if "nicknames" not in config:
        config["nicknames"] = {}
    config["nicknames"][camera_id] = nickname
    save_config(config)


def get_motion_alerts_enabled() -> bool:
    """Check if motion alerts are enabled in config."""
    config = load_config()
    if config is None:
        return False
    return config.get("motion_alerts_enabled", False)


def set_motion_alerts_enabled(enabled: bool):
    """Save motion alerts enabled state to config file."""
    config = load_config()
    if config is None:
        config = {}
    config["motion_alerts_enabled"] = enabled
    save_config(config)
    logger.info(f"Motion alerts {'enabled' if enabled else 'disabled'}")


def get_last_stream_time() -> float:
    """Get timestamp of last livestream from config (for cross-process cooldown)."""
    config = load_config()
    if config is None:
        return 0.0
    return config.get("last_stream_time", 0.0)


def set_last_stream_time(timestamp: float = None):
    """Save last livestream timestamp to config (for cross-process cooldown)."""
    if timestamp is None:
        timestamp = time.time()
    config = load_config()
    if config is None:
        config = {}
    config["last_stream_time"] = timestamp
    save_config(config)


def get_clip_save_directory() -> str:
    """Get the configured clip save directory."""
    config = load_config()
    if config is None:
        return ""
    return config.get("clip_save_directory", "")


def set_clip_save_directory(directory: str):
    """Save the clip save directory to config."""
    config = load_config()
    if config is None:
        config = {}
    config["clip_save_directory"] = directory
    save_config(config)


def get_motion_clips_directory() -> str:
    """Get the configured motion-daemon recordings directory, if any.

    This is separate from clip_save_directory (an export target for clips
    downloaded from Blink's cloud): it's a directory the clips browser should
    also scan as a source, typically an sshfs/NFS mount of the headless
    server's recording output. Empty/unset disables scanning it.
    """
    config = load_config()
    if config is None:
        return ""
    return config.get("motion_clips_directory", "")


def set_motion_clips_directory(directory: str):
    """Save the motion-daemon recordings directory to config."""
    config = load_config()
    if config is None:
        config = {}
    config["motion_clips_directory"] = directory
    save_config(config)


def get_motion_clips_remote() -> str:
    """Get the configured sshfs remote spec (e.g. 'enoch:/srv/media/cameras')
    for the motion clips directory, if any."""
    config = load_config()
    if config is None:
        return ""
    return config.get("motion_clips_remote", "")


def set_motion_clips_remote(remote: str):
    """Save the sshfs remote spec for the motion clips directory to config."""
    config = load_config()
    if config is None:
        config = {}
    config["motion_clips_remote"] = remote
    save_config(config)


def remount_motion_clips_directory():
    """Unmount and re-mount the sshfs motion clips directory.

    sshfs's directory listing can go stale after files are added/removed on
    the remote side out of band (e.g. the daemon writing a new clip) --
    entries that no longer exist on the server can keep showing up locally,
    or vice versa, until the mount is refreshed. Remounting is the reliable
    fix; there's no cache-invalidation call to make instead.

    Returns:
        (success: bool, message: str)
    """
    import subprocess

    local_dir = get_motion_clips_directory()
    remote = get_motion_clips_remote()

    if not local_dir or not remote:
        return False, "Motion clips directory/remote not configured"

    subprocess.run(["fusermount", "-u", local_dir], capture_output=True)

    try:
        result = subprocess.run(
            [
                "sshfs", remote, local_dir,
                "-o", "reconnect,ServerAliveInterval=15,ServerAliveCountMax=3",
            ],
            capture_output=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        return False, "sshfs mount timed out"
    except FileNotFoundError:
        return False, "sshfs not found"

    if result.returncode != 0:
        return False, f"Mount failed: {result.stderr.decode(errors='replace')[:200]}"

    return True, f"Remounted {local_dir}"


async def save_credentials(blink):
    """Save auth credentials to file."""
    with open(CREDENTIALS_FILE, 'w') as f:
        json.dump(blink.auth.login_attributes, f, indent=2)


async def load_credentials():
    """Load auth credentials from file."""
    if not CREDENTIALS_FILE.exists():
        return None
    try:
        with open(CREDENTIALS_FILE, 'r') as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return None


def draw_login_screen(stdscr, email="", status_msg="", show_password=False, show_pin=False):
    """Draw the login screen."""
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        # Title
        title = "═══ BLINK LOGIN ═══"
        stdscr.addstr(2, w // 2 - len(title) // 2, title, curses.A_BOLD)

        # Box dimensions
        box_width = min(60, w - 4)
        box_height = 12
        box_x = w // 2 - box_width // 2
        box_y = h // 2 - box_height // 2

        # Draw box
        draw_box(stdscr, box_y, box_x, box_height, box_width, "Login")

        # Instructions
        if not show_password and not show_pin:
            stdscr.addstr(box_y + 2, box_x + 4, "Enter your Blink account email:")
            stdscr.addstr(box_y + 4, box_x + 4, "Email: ")
            if email:
                stdscr.addstr(box_y + 4, box_x + 11, email)
        elif show_password:
            stdscr.addstr(box_y + 2, box_x + 4, f"Email: {email}")
            stdscr.addstr(box_y + 4, box_x + 4, "Enter your password:")
            stdscr.addstr(box_y + 6, box_x + 4, "Password: ")
        elif show_pin:
            stdscr.addstr(box_y + 2, box_x + 4, "2FA verification required.")
            stdscr.addstr(box_y + 3, box_x + 4, "Check your email/phone for the PIN.")
            stdscr.addstr(box_y + 5, box_x + 4, "PIN: ")

        # Status message
        if status_msg:
            stdscr.addstr(box_y + box_height - 2, box_x + 4, status_msg[:box_width-8], curses.A_DIM)

        # Hints
        hints = "Enter to submit | Esc to cancel"
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)

        stdscr.refresh()
    except curses.error:
        pass


async def run_login_screen(stdscr):
    """Run the interactive login screen.

    Returns:
        Tuple of (success: bool, auth_data: dict or None)
    """
    email = ""
    password = ""

    # Phase 1: Get email (manual input to handle Escape)
    draw_login_screen(stdscr, email, "")
    curses.curs_set(1)
    stdscr.timeout(-1)

    h, w = stdscr.getmaxyx()
    box_width = min(60, w - 4)
    box_x = w // 2 - box_width // 2
    box_y = h // 2 - 6

    # Manual email input
    email = ""
    stdscr.move(box_y + 4, box_x + 11)
    while True:
        ch = stdscr.getch()
        if ch == ord('\n') or ch == 10:
            break
        elif ch == 27:  # Escape
            curses.curs_set(0)
            return False, None
        elif ch == curses.KEY_BACKSPACE or ch == 127 or ch == 8:
            if email:
                email = email[:-1]
                stdscr.addstr(box_y + 4, box_x + 11, " " * 40)
                stdscr.addstr(box_y + 4, box_x + 11, email)
                stdscr.refresh()
        elif 32 <= ch <= 126:  # Printable characters
            if len(email) < 40:
                email += chr(ch)
                stdscr.addstr(box_y + 4, box_x + 11, email)
                stdscr.refresh()

    if not email.strip():
        curses.curs_set(0)
        return False, None

    email = email.strip()

    # Phase 2: Get password (masked)
    curses.noecho()
    draw_login_screen(stdscr, email, "", show_password=True)

    # Manual password input with masking
    password = ""
    stdscr.move(box_y + 6, box_x + 14)
    while True:
        ch = stdscr.getch()
        if ch == ord('\n') or ch == 10:
            break
        elif ch == 27:  # Escape
            curses.curs_set(0)
            return False, None
        elif ch == curses.KEY_BACKSPACE or ch == 127 or ch == 8:
            if password:
                password = password[:-1]
                # Clear and redraw asterisks
                stdscr.addstr(box_y + 6, box_x + 14, " " * 40)
                stdscr.addstr(box_y + 6, box_x + 14, "*" * len(password))
                stdscr.refresh()
        elif 32 <= ch <= 126:  # Printable characters
            password += chr(ch)
            stdscr.addstr(box_y + 6, box_x + 14, "*" * len(password))
            stdscr.refresh()

    curses.curs_set(0)

    if not password:
        return False, None

    # Phase 3: Attempt login
    draw_login_screen(stdscr, email, "Connecting to Blink...")

    try:
        session = ClientSession()
        blink = Blink(session=session)
        blink.auth = Auth(
            {"username": email, "password": password},
            session=session
        )

        try:
            await blink.start()
        except BlinkTwoFARequiredError:
            # Phase 4: Get 2FA PIN (manual input to handle Escape)
            draw_login_screen(stdscr, email, "", show_pin=True)
            curses.curs_set(1)

            pin = ""
            stdscr.move(box_y + 5, box_x + 9)
            while True:
                ch = stdscr.getch()
                if ch == ord('\n') or ch == 10:
                    break
                elif ch == 27:  # Escape
                    curses.curs_set(0)
                    await session.close()
                    return False, None
                elif ch == curses.KEY_BACKSPACE or ch == 127 or ch == 8:
                    if pin:
                        pin = pin[:-1]
                        stdscr.addstr(box_y + 5, box_x + 9, " " * 10)
                        stdscr.addstr(box_y + 5, box_x + 9, pin)
                        stdscr.refresh()
                elif 48 <= ch <= 57:  # Only digits 0-9
                    if len(pin) < 10:
                        pin += chr(ch)
                        stdscr.addstr(box_y + 5, box_x + 9, pin)
                        stdscr.refresh()

            curses.curs_set(0)

            if not pin.strip():
                await session.close()
                return False, None

            pin = pin.strip()

            draw_login_screen(stdscr, email, "Verifying PIN...")

            result = await blink.auth.complete_2fa_login(pin)
            if not result:
                draw_login_screen(stdscr, email, "2FA verification failed!")
                await asyncio.sleep(2)
                await session.close()
                return False, None

            # Restart to complete setup
            await blink.start()

        # Save credentials
        await save_credentials(blink)

        # Also save email to config for reference
        config = load_config() or {}
        config["username"] = email
        config["password"] = password  # Needed for token refresh
        save_config(config)

        draw_login_screen(stdscr, email, "Login successful!")
        await asyncio.sleep(1)

        await session.close()
        return True, {"username": email, "password": password}

    except Exception as e:
        draw_login_screen(stdscr, email, f"Error: {str(e)[:40]}")
        await asyncio.sleep(2)
        return False, None


class BlinkController:
    def __init__(self):
        self.blink = None
        self.session = None
        self.last_error = None

    async def connect(self):
        """Connect to Blink API with authentication.

        Never prompts for input: this may run under curses, which owns
        stdin/stdout while active. If 2FA re-verification is required, this
        fails with last_error set and the caller must run blink-login.py
        (outside the TUI) to complete verification, then retry.
        """
        self.last_error = None
        config = load_config()
        if not config:
            self.last_error = f"No config found at {CONFIG_FILE}"
            logger.error(self.last_error)
            return False

        try:
            self.session = ClientSession()
            self.blink = Blink(session=self.session)

            # Check for saved credentials first
            saved_creds = await load_credentials()

            if saved_creds:
                logger.info("Using saved credentials")
                self.blink.auth = Auth(saved_creds, session=self.session)
            else:
                logger.info("No saved credentials, using config username/password")
                self.blink.auth = Auth(
                    {
                        "username": config["username"],
                        "password": config["password"]
                    },
                    session=self.session
                )

            try:
                await self.blink.start()
            except BlinkTwoFARequiredError:
                self.last_error = (
                    "2FA re-verification required. Run blink-login.py from a "
                    "terminal (outside the TUI), then restart."
                )
                logger.warning(self.last_error)
                return False

            if not self.blink.available:
                self.last_error = "Login failed. Run blink-login.py to re-authenticate."
                logger.error(self.last_error)
                return False

            # Save credentials after successful auth
            await save_credentials(self.blink)
            logger.info(f"Credentials saved to {CREDENTIALS_FILE}")

            return True

        except Exception as e:
            self.last_error = f"Connection error: {e}"
            logger.exception("connect() failed")
            return False

    async def disconnect(self):
        """Clean shutdown."""
        if self.session and not self.session.closed:
            await self.session.close()

    def get_cameras(self):
        """Return dict of camera names -> camera objects."""
        if not self.blink:
            return {}
        return dict(self.blink.cameras)


def generate_thumbnail(video_path, output_path=None):
    """Generate thumbnail from video using ffmpeg.

    Args:
        video_path: Path to the video file
        output_path: Path for thumbnail (default: same name with .thumb.jpg)

    Returns:
        Path to thumbnail if successful, None if failed
    """
    import subprocess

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
    """Scan CLIPS_DIR, and the configured motion-daemon directory if set, for clips.

    Thumbnails are always generated locally via ffmpeg (first-frame extraction,
    see generate_thumbnail()) regardless of where a clip came from -- there's no
    dependency on Blink's cloud thumbnail service, so this works the same for
    clips downloaded from Blink and for motion-daemon recordings pulled straight
    from the camera's live stream.

    Returns:
        List of dicts sorted by timestamp descending: [{path, camera, timestamp, thumbnail_path}]
    """
    clips = []

    directories = [CLIPS_DIR]
    motion_dir = get_motion_clips_directory()
    if motion_dir:
        directories.append(Path(motion_dir).expanduser())

    seen_paths = set()

    for clips_dir in directories:
        if not clips_dir.exists():
            continue

        for mp4_file in clips_dir.glob("*.mp4"):
            resolved = mp4_file.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)

            filename = mp4_file.stem  # without extension

            # blink-motion-daemon.py recordings: {nickname}_{utc-timestamp}Z,
            # e.g. driveway_20260828T200332Z -- these come straight from the
            # camera's live stream, not Blink's cloud, so there's no server-side
            # equivalent and no subscription dependency.
            daemon_match = re.match(r'^(.+)_(\d{8})T(\d{6})Z$', filename)

            # Check if this is a local recording (has -live or -manual suffix)
            is_local_recording = filename.endswith('-live') or filename.endswith('-manual')

            if daemon_match:
                nickname_slug, date_str, time_str = daemon_match.groups()
                camera_name = nickname_slug.replace('-', ' ').title()
                try:
                    ts_utc = datetime.strptime(
                        f"{date_str} {time_str}", "%Y%m%d %H%M%S"
                    ).replace(tzinfo=timezone.utc)
                    ts = ts_utc.astimezone()
                    timestamp_display = ts.strftime("%m/%d %I:%M %p")
                except ValueError:
                    ts = datetime.min.replace(tzinfo=timezone.utc)
                    timestamp_display = filename
            else:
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


def draw_clips_list(stdscr, clips, selected_index, scroll_offset):
    """Draw the clips list UI with thumbnails.

    Args:
        stdscr: curses window
        clips: List of clip dicts from get_local_clips()
        selected_index: Currently selected clip index
        scroll_offset: First visible clip index for scrolling
    """
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        # Title
        title = "═══ MOTION CLIPS ═══"
        stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

        # Calculate visible area - larger row height for bigger thumbnails
        content_top = 3
        content_bottom = h - 3
        visible_rows = content_bottom - content_top
        row_height = 12  # Each clip takes 12 rows for 240x180 thumbnail
        visible_count = max(1, visible_rows // row_height)

        # Box dimensions - centered
        box_width = min(w - 4, 60)
        box_left = w // 2 - box_width // 2

        # Draw clips with rounded corner boxes
        for i in range(visible_count):
            clip_idx = scroll_offset + i
            if clip_idx >= len(clips):
                break

            clip = clips[clip_idx]
            y = content_top + (i * row_height)
            selected = (clip_idx == selected_index)

            # Build header: "Camera - Timestamp"
            camera = clip.get('camera', 'Unknown')
            timestamp = clip['timestamp_display']
            header = f" {camera} ─ {timestamp} "

            # Draw rounded box
            attr = curses.A_BOLD if selected else curses.A_NORMAL

            # Top line with header: ╭─ Camera ─ Timestamp ─────╮
            top_line = "╭─" + header + "─" * (box_width - len(header) - 3) + "╮"
            stdscr.addstr(y, box_left, top_line[:box_width], attr)

            # Side lines for thumbnail area
            for row in range(1, row_height - 1):
                if y + row < content_bottom:
                    stdscr.addstr(y + row, box_left, "│", attr)
                    stdscr.addstr(y + row, box_left + box_width - 1, "│", attr)

            # Bottom line: ╰──────────────────────────╯
            if y + row_height - 1 < content_bottom:
                bottom_line = "╰" + "─" * (box_width - 2) + "╯"
                stdscr.addstr(y + row_height - 1, box_left, bottom_line[:box_width], attr)

            # Selection indicator
            if selected:
                stdscr.addstr(y, box_left + box_width + 1, "◀", curses.A_BOLD)

        # Scroll indicator
        if len(clips) > visible_count:
            scroll_pct = scroll_offset / max(1, len(clips) - visible_count)
            indicator_y = content_top + int(scroll_pct * (visible_rows - 1))
            stdscr.addstr(indicator_y, w - 2, "█")
            # Show count
            count_text = f"{selected_index + 1}/{len(clips)}"
            stdscr.addstr(2, w - len(count_text) - 2, count_text, curses.A_DIM)

        # Button bar with rounded boxes (key:Label format)
        buttons = [("s:Save", 's'), ("l:Live", 'l'), ("c:Sync", 'c'), ("r:Remount", 'r'), ("q:Back", 'q')]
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

        # Navigation hints with save directory info
        save_dir = get_clip_save_directory()
        if save_dir:
            dir_display = save_dir if len(save_dir) <= 30 else "..." + save_dir[-27:]
            hints = f"↑/↓:Navigate | Enter:Play | S:Set dir | Save→{dir_display}"
        else:
            hints = "↑/↓:Navigate | Enter:Play | S:Set save directory"
        # Truncate if too wide
        if len(hints) > w - 4:
            hints = hints[:w - 7] + "..."
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)

        stdscr.refresh()
    except curses.error:
        pass


def get_clips_button_positions(stdscr):
    """Calculate button positions for clips view click detection."""
    return get_button_positions(stdscr, buttons=[("s:Save", 's'), ("l:Live", 'l'), ("c:Sync", 'c'), ("r:Remount", 'r'), ("q:Back", 'q')])


def display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count):
    """Display thumbnails for visible clips using Kitty graphics.

    Args:
        stdscr: curses window
        clips: List of clip dicts
        scroll_offset: First visible clip index
        visible_count: Number of visible clips
    """
    h, w = stdscr.getmaxyx()
    content_top = 3
    row_height = 12  # Match draw_clips_list row height

    # Box dimensions for centering calculation
    box_width = min(w - 4, 60)
    box_left = w // 2 - box_width // 2
    # Thumbnail is ~240px wide, roughly 24-28 terminal columns
    # Center in box: (box_width - thumb_cols) / 2 + box_left
    thumb_cols = 28  # Approximate terminal columns for 240px
    thumb_col = box_left + (box_width - thumb_cols) // 2  # Center in box

    # Clear previous thumbnails
    sys.stdout.write('\033_Ga=d\033\\')
    sys.stdout.flush()

    for i in range(visible_count):
        clip_idx = scroll_offset + i
        if clip_idx >= len(clips):
            break

        clip = clips[clip_idx]
        thumb_path = clip.get('thumbnail_path')

        if thumb_path and Path(thumb_path).exists():
            # Position inside box: 1 row below header, vertically centered
            y = content_top + (i * row_height) + 2

            try:
                with open(thumb_path, 'rb') as f:
                    thumb_bytes = f.read()

                # Use ANSI escape to set absolute cursor position (1-indexed)
                # This prevents the staircase effect
                sys.stdout.write(f'\033[{y + 1};{thumb_col + 1}H')
                sys.stdout.flush()

                # Send larger thumbnail (240x180 pixels)
                send_kitty_graphics(thumb_bytes, max_width=240, max_height=180)
            except Exception as e:
                logger.debug(f"Failed to display thumbnail: {e}")


async def run_clips_view(stdscr, controller):
    """Run the clips list view.

    Args:
        stdscr: curses window
        controller: BlinkController instance

    Returns:
        True to return to camera list
    """
    clips = get_local_clips()
    selected_index = 0
    scroll_offset = 0

    # Calculate visible count - row height matches thumbnail size
    h, w = stdscr.getmaxyx()
    content_top = 3
    content_bottom = h - 3
    visible_rows = content_bottom - content_top
    row_height = 12  # Matches draw_clips_list for 240x180 thumbnails
    visible_count = max(1, visible_rows // row_height)

    # Handle empty state
    if not clips:
        def draw_empty_clips():
            stdscr.clear()
            title = "═══ MOTION CLIPS ═══"
            stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

            msg = "No clips downloaded."
            hint = "Click Sync or press 'c' to sync clips from Blink."
            stdscr.addstr(h // 2, w // 2 - len(msg) // 2, msg, curses.A_DIM)
            stdscr.addstr(h // 2 + 1, w // 2 - len(hint) // 2, hint, curses.A_DIM)

            # Button bar (key:Label format)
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
            # Navigation hints
            hints = "↑/↓/Scroll:Navigate | Enter/Click:Select"
            stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)
            stdscr.refresh()

        draw_empty_clips()

        while True:
            key = stdscr.getch()
            if key == ord('q') or key == 27:
                return True
            elif key == ord('c'):
                # Sync clips (downloads new, deletes removed)
                await sync_clips(controller.blink, stdscr)
                clips = get_local_clips()
                if clips:
                    break  # Continue to main clips view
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

    # Draw initial view
    draw_clips_list(stdscr, clips, selected_index, scroll_offset)
    display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

    while True:
        key = stdscr.getch()

        if key == ord('q') or key == 27:
            # Clear thumbnails before leaving
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            return True

        elif key == curses.KEY_UP or key == ord('k'):
            if selected_index > 0:
                selected_index -= 1
                # Adjust scroll if needed
                if selected_index < scroll_offset:
                    scroll_offset = selected_index
                draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == curses.KEY_DOWN or key == ord('j'):
            if selected_index < len(clips) - 1:
                selected_index += 1
                # Adjust scroll if needed
                if selected_index >= scroll_offset + visible_count:
                    scroll_offset = selected_index - visible_count + 1
                draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('\n') or key == 10:
            # Play selected clip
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
            # Sync clips (downloads new, deletes removed)
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            await sync_clips(controller.blink, stdscr)
            # Brief pause to show sync result message
            await asyncio.sleep(1.5)
            clips = get_local_clips()
            selected_index = min(selected_index, max(0, len(clips) - 1))
            scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('r'):
            # Remount the motion-daemon clips directory (clears stale sshfs listings)
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            stdscr.addstr(h - 1, 2, "Remounting...".ljust(w - 4), curses.A_DIM)
            stdscr.refresh()
            success, message = remount_motion_clips_directory()
            stdscr.addstr(h - 1, 2, message[:w-4].ljust(w - 4), curses.A_DIM)
            stdscr.refresh()
            await asyncio.sleep(1.5)
            clips = get_local_clips()
            selected_index = min(selected_index, max(0, len(clips) - 1))
            scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == ord('l'):
            # Launch livestream for the camera that took this clip
            if clips:
                clip = clips[selected_index]
                clip_camera = clip.get('camera', '')
                # Find camera in controller by matching nickname or name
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
            # Save clip to configured directory
            if clips:
                save_dir = get_clip_save_directory()
                if not save_dir:
                    # Prompt for directory first, showing home as hint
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
                            # Expand ~ and resolve path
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
                        # Create directory if it doesn't exist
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
            # Set/change save directory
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
                    # Expand ~ and resolve path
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
            # Recalculate dimensions
            h, w = stdscr.getmaxyx()
            content_top = 3
            content_bottom = h - 3
            visible_rows = content_bottom - content_top
            visible_count = max(1, visible_rows // row_height)
            # Adjust scroll
            scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            draw_clips_list(stdscr, clips, selected_index, scroll_offset)
            display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)

        elif key == curses.KEY_MOUSE:
            try:
                _, mx, my, _, bstate = curses.getmouse()
                # Check for scroll wheel
                if bstate & curses.BUTTON4_PRESSED:  # Scroll up
                    if selected_index > 0:
                        selected_index -= 1
                        if selected_index < scroll_offset:
                            scroll_offset = selected_index
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                elif bstate & curses.BUTTON5_PRESSED:  # Scroll down
                    if selected_index < len(clips) - 1:
                        selected_index += 1
                        if selected_index >= scroll_offset + visible_count:
                            scroll_offset = selected_index - visible_count + 1
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                elif bstate & curses.BUTTON1_CLICKED:  # Click
                    # Check for button clicks first
                    button_positions = get_clips_button_positions(stdscr)
                    button_clicked = None
                    for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                        if y_start <= my <= y_end and x_start <= mx < x_end:
                            button_clicked = btn_key
                            break

                    if button_clicked == 'q':
                        # Back - clear thumbnails and return
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        return True
                    elif button_clicked == 'l':
                        # Launch livestream for selected clip's camera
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
                    elif button_clicked == 'c':
                        # Sync clips
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        await sync_clips(controller.blink, stdscr)
                        await asyncio.sleep(1.5)
                        clips = get_local_clips()
                        selected_index = min(selected_index, max(0, len(clips) - 1))
                        scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                    elif button_clicked == 'r':
                        # Remount the motion-daemon clips directory
                        sys.stdout.write('\033_Ga=d\033\\')
                        sys.stdout.flush()
                        stdscr.addstr(h - 1, 2, "Remounting...".ljust(w - 4), curses.A_DIM)
                        stdscr.refresh()
                        success, message = remount_motion_clips_directory()
                        stdscr.addstr(h - 1, 2, message[:w-4].ljust(w - 4), curses.A_DIM)
                        stdscr.refresh()
                        await asyncio.sleep(1.5)
                        clips = get_local_clips()
                        selected_index = min(selected_index, max(0, len(clips) - 1))
                        scroll_offset = min(scroll_offset, max(0, len(clips) - visible_count))
                        draw_clips_list(stdscr, clips, selected_index, scroll_offset)
                        display_clip_thumbnails(stdscr, clips, scroll_offset, visible_count)
                    elif button_clicked == 's':
                        # Save clip to configured directory
                        if clips:
                            save_dir = get_clip_save_directory()
                            if not save_dir:
                                # Prompt for directory first, showing home as hint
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
                    elif button_clicked is None:
                        # Check if click is within a clip box (centered)
                        box_width = min(w - 4, 60)
                        box_left = w // 2 - box_width // 2
                        box_right = box_left + box_width

                        # Only respond if click is within box x-bounds
                        if box_left <= mx < box_right:
                            clicked_row = (my - content_top) // row_height
                            clicked_index = scroll_offset + clicked_row
                            if 0 <= clicked_index < len(clips):
                                selected_index = clicked_index
                                # Play on click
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


def draw_feed_view(stdscr, camera_name, status_msg="", image_displayed=False, auto_refresh=False, is_armed=False):
    """Draw the camera feed view UI.

    Args:
        stdscr: curses window
        camera_name: Name of the camera being viewed
        status_msg: Status message to display (e.g., "Loading...", "Last refresh: 12:34")
        image_displayed: Whether an image is currently displayed (affects layout)
        auto_refresh: Whether auto-refresh is enabled
        is_armed: Whether the camera motion detection is armed
    """
    try:
        stdscr.clear()
        h, w = stdscr.getmaxyx()

        # Title bar with camera name and indicators
        title = f"═══ {camera_name.upper()} ═══"
        if auto_refresh:
            title += " [AUTO]"
        stdscr.addstr(1, w // 2 - len(title) // 2, title, curses.A_BOLD)

        # Status line
        if status_msg:
            stdscr.addstr(3, w // 2 - len(status_msg) // 2, status_msg, curses.A_DIM)

        # Image area placeholder (if no image)
        if not image_displayed:
            img_area_y = h // 2 - 2
            placeholder = "[ No image loaded ]"
            stdscr.addstr(img_area_y, w // 2 - len(placeholder) // 2, placeholder, curses.A_DIM)
            hint = "Press 'r' to refresh"
            stdscr.addstr(img_area_y + 2, w // 2 - len(hint) // 2, hint, curses.A_DIM)

        # Button bar with rounded boxes (key:Label format)
        buttons = [("q:Back", 'q'), ("r:Refresh", 'r'), ("a:Auto", 'a'), ("l:Live", 'l'), ("d:Arm", 'd'), ("n:Rename", 'n')]
        button_strs = [f"╭{'─'*(len(b[0])+2)}╮" for b in buttons]
        button_labels = [f"│ {b[0]} │" for b in buttons]
        button_bottoms = [f"╰{'─'*(len(b[0])+2)}╯" for b in buttons]

        total_width = sum(len(s) for s in button_strs) + (len(buttons) - 1) * 2
        start_x = w // 2 - total_width // 2

        current_x = start_x
        for i, (top, mid, bot) in enumerate(zip(button_strs, button_labels, button_bottoms)):
            # Special handling for arm button - show dot indicator when armed
            if buttons[i][1] == 'd' and is_armed:
                top = top[:-1] + "●"  # Replace ╮ with ● to indicate armed
            stdscr.addstr(h - 5, current_x, top)
            stdscr.addstr(h - 4, current_x, mid)
            stdscr.addstr(h - 3, current_x, bot)
            current_x += len(top) + 2

        # Navigation hints
        hints = "Enter/Click:Action"
        stdscr.addstr(h - 2, w // 2 - len(hints) // 2, hints, curses.A_DIM)

        stdscr.refresh()
    except curses.error:
        pass


def get_feed_button_positions(stdscr):
    """Calculate button positions for feed view click detection."""
    return get_button_positions(stdscr, buttons=[("q:Back", 'q'), ("r:Refresh", 'r'), ("a:Auto", 'a'), ("l:Live", 'l'), ("d:Arm", 'd'), ("n:Rename", 'n')])


async def launch_live_stream(camera, camera_name=None):
    """Launch live stream in mpv via local relay server, with automatic recording.

    Args:
        camera: Camera object from blinkpy
        camera_name: Optional camera name for recording filename

    Returns:
        True if launched successfully, False otherwise
    """
    import subprocess

    # Set cooldown timestamp in config (shared across TUI and daemon processes)
    # This prevents daemon from re-triggering when user closes stream
    set_last_stream_time()

    try:
        logger.info(f"Launching live stream for camera: {camera.name}")

        # Initialize livestream - returns BlinkLiveStream object
        logger.debug("Calling init_livestream()")
        stream = await camera.init_livestream()
        logger.debug(f"init_livestream() returned stream object")

        # Start local relay server
        logger.debug("Starting local relay server")
        await stream.start()
        local_url = stream.url
        logger.info(f"Local relay server started at: {local_url}")

        # Start feeding from Blink in background
        async def feed_stream():
            try:
                await stream.feed()
            except Exception as e:
                logger.error(f"Stream feed error: {e}")

        asyncio.create_task(feed_stream())

        # Give the feed a moment to connect
        await asyncio.sleep(0.5)

        # Build output path for recording
        output_path = None
        if camera_name:
            CLIPS_DIR.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y-%m-%dt%H-%M-%S")
            display_name = get_camera_nickname(camera_name)
            safe_name = display_name.lower().replace(' ', '-').replace('_', '-')
            output_filename = f"{safe_name}-{timestamp}-live.mp4"
            output_path = CLIPS_DIR / output_filename

        # Use single ffmpeg with tee muxer to both record and pipe to mpv
        # This avoids two processes competing for the same stream
        mpv_log = LOG_DIR / "mpv.log"
        if output_path:
            # Tee muxer: write to file AND pipe to mpv
            logger.info(f"Launching ffmpeg tee to {output_path} and mpv")
            # The relay's MPEG-TS stream carries raw H.264/AAC codec tags that
            # the mp4 muxer rejects outright ("Tag [...] incompatible with
            # output codec id"). tee requires every slave muxer to succeed at
            # writing its header, so without these overrides the mp4 slave's
            # failure aborts the whole process before any bytes reach mpv on
            # pipe:1 -- black window, "Failed to recognize file format", and
            # a 0-byte recording, all from the same cause.
            cmd = (
                f'ffmpeg -i {local_url} -c copy '
                f'-tag:v:0 avc1 -tag:a:0 mp4a -tag:a:1 mp4a -t 300 '
                f'-f tee -map 0:v -map 0:a? '
                f'"[f=mp4]{output_path}|[f=mpegts]pipe:1" 2>/dev/null | '
                f'mpv --title="Blink Live" --force-window=immediate '
                f'--keep-open=yes --cache=yes -'
            )
        else:
            # No recording, just pipe to mpv
            logger.info(f"Launching ffmpeg+mpv with URL: {local_url}")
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


async def load_camera_image(stdscr, controller, camera):
    """Load camera image from cache, refreshing if needed.

    Args:
        stdscr: curses window (for status updates)
        controller: BlinkController instance
        camera: Camera object from blinkpy

    Returns:
        Image bytes or None if failed
    """
    try:
        # Refresh to get latest cached image
        await controller.blink.refresh()

        # Get image from cache
        image_bytes = camera.image_from_cache
        return image_bytes
    except Exception:
        return None


def update_status_line(stdscr, status_msg):
    """Update just the status line without clearing the screen/image."""
    try:
        h, w = stdscr.getmaxyx()
        # Clear the status line area and write new status
        stdscr.addstr(3, 0, " " * w)
        stdscr.addstr(3, w // 2 - len(status_msg) // 2, status_msg, curses.A_DIM)
        stdscr.refresh()
    except curses.error:
        pass


async def refresh_camera_snapshot(stdscr, controller, camera, camera_name):
    """Request new snapshot from camera with countdown animation.

    Args:
        stdscr: curses window
        controller: BlinkController instance
        camera: Camera object from blinkpy
        camera_name: Name of the camera

    Returns:
        Image bytes or None if failed
    """
    try:
        # Request new snapshot - just update status line, keep image visible
        update_status_line(stdscr, "Requesting new snapshot...")
        await camera.snap_picture()

        # Wait 2 seconds (camera needs time to capture, snap_picture already took some time)
        # Keep old image visible during countdown
        for i in range(2, 0, -1):
            update_status_line(stdscr, f"Waiting for camera... {i}s")
            await asyncio.sleep(1)

        # Refresh to get the new image. blinkpy throttles refresh() to once
        # per DEFAULT_REFRESH (30s) and silently no-ops otherwise -- force=True
        # bypasses that, since this refresh was explicitly requested by the
        # user pressing 'r' and they expect it to actually happen now.
        update_status_line(stdscr, "Fetching image...")
        await controller.blink.refresh(force=True)

        # Get image from cache
        image_bytes = camera.image_from_cache
        return image_bytes
    except Exception:
        return None


async def run_feed_view(stdscr, controller, camera_name, camera):
    """Run the camera feed view.

    Args:
        stdscr: curses window
        controller: BlinkController instance
        camera_name: Name of the camera (raw ID from blinkpy)
        camera: Camera object from blinkpy

    Returns:
        True to return to camera list, False to quit entirely
    """
    image_bytes = None
    fallback_path = None
    last_refresh_time = 0  # Epoch time of last refresh
    auto_refresh_interval = 60  # Auto-refresh every 60 seconds
    min_manual_interval = 10  # Minimum 10 seconds for manual refresh
    auto_refresh = False  # Auto-refresh disabled by default
    image_displayed = False
    display_name = get_camera_nickname(camera_name)  # Use nickname for display

    # Find sync module for this camera (for arm status)
    sync_module = None
    for sync in controller.blink.sync.values():
        if hasattr(camera, 'sync_module') and camera.sync_module == sync.name:
            sync_module = sync
            break
        elif hasattr(camera, 'network_id') and hasattr(sync, 'network_id') and camera.network_id == sync.network_id:
            sync_module = sync
            break
    # Fallback to first sync module if not found
    if sync_module is None and controller.blink.sync:
        sync_module = list(controller.blink.sync.values())[0]

    # Get initial arm state from API, then track locally after changes
    def get_initial_arm_state():
        """Get arm state from API - only used for initial load."""
        if not sync_module:
            return False

        networks = controller.blink.homescreen.get('networks', [])

        # Try homescreen first (more reliable)
        try:
            for net in networks:
                if net.get('id') == sync_module.network_id:
                    return net.get('armed', False)
            # If no ID match but only one network, use it
            if len(networks) == 1:
                return networks[0].get('armed', False)
        except Exception:
            pass
        # Fallback to network_info
        try:
            return sync_module.network_info.get("network", {}).get("armed", False)
        except Exception:
            pass
        return False

    is_armed = get_initial_arm_state()  # Track state locally

    # Initial image load - get fresh snapshot
    draw_feed_view(stdscr, display_name, "Loading fresh snapshot...", False, auto_refresh, is_armed)
    image_bytes = await refresh_camera_snapshot(stdscr, controller, camera, camera_name)

    if image_bytes:
        last_refresh_time = time.time()
        timestamp = datetime.now().strftime("%H:%M:%S")
        # Clear screen and show UI without the placeholder
        draw_feed_view(stdscr, display_name, f"Loaded at {timestamp}", True, auto_refresh, is_armed)
        # Display image once
        success, fallback_path = display_image(stdscr, image_bytes)
        if success:
            image_displayed = True
        elif fallback_path:
            draw_feed_view(stdscr, display_name, f"Saved: {fallback_path} ({timestamp})", False, auto_refresh, is_armed)
    else:
        draw_feed_view(stdscr, display_name, "No image available - press 'r' to refresh", False, auto_refresh, is_armed)

    while True:
        # Check for auto-refresh
        if auto_refresh and last_refresh_time > 0:
            elapsed = time.time() - last_refresh_time
            if elapsed >= auto_refresh_interval:
                # Time for auto-refresh - keep old image visible during fetch
                image_bytes = await refresh_camera_snapshot(
                    stdscr, controller, camera, camera_name
                )

                if image_bytes:
                    last_refresh_time = time.time()
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    # Clear old image right before displaying new one
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    draw_feed_view(stdscr, display_name, f"Auto-refresh at {timestamp}", True, auto_refresh, is_armed)
                    success, fallback_path = display_image(stdscr, image_bytes)
                    image_displayed = success

        key = stdscr.getch()

        if key == ord('q') or key == 27:  # q or Esc
            # Clear Kitty graphics before leaving
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            return True  # Return to camera list

        elif key == ord('a'):  # Toggle auto-refresh
            auto_refresh = not auto_refresh
            h, w = stdscr.getmaxyx()
            status = "Auto-refresh ON (60s)" if auto_refresh else "Auto-refresh OFF"
            # Update title to show [AUTO] indicator
            title = f"═══ {display_name.upper()} ═══"
            if auto_refresh:
                title += " [AUTO]"
            stdscr.addstr(1, w // 2 - len(title) // 2, title.ljust(50), curses.A_BOLD)
            stdscr.addstr(3, w // 2 - len(status) // 2, status.ljust(40), curses.A_DIM)
            stdscr.refresh()

        elif key == ord('l'):  # Launch live stream
            h, w = stdscr.getmaxyx()
            stdscr.addstr(3, w // 2 - 15, "Launching live stream...".ljust(40), curses.A_DIM)
            stdscr.refresh()

            success = await launch_live_stream(camera, camera_name)

            if success:
                stdscr.addstr(3, w // 2 - 15, "Live stream recording to clips/".ljust(40), curses.A_DIM)
            else:
                stdscr.addstr(3, w // 2 - 15, "Failed to launch live stream".ljust(40), curses.A_DIM)
            stdscr.refresh()

        elif key == ord('n'):  # Set nickname
            h, w = stdscr.getmaxyx()
            # Show prompt at bottom
            prompt = "Enter nickname (empty to cancel): "
            stdscr.addstr(h - 2, 0, " " * w)  # Clear instruction line
            stdscr.addstr(h - 2, 2, prompt)
            stdscr.refresh()
            # Enable echo and cursor for input
            curses.echo()
            curses.curs_set(1)
            try:
                # Get input (limited to 30 chars)
                stdscr.timeout(-1)  # Blocking input
                nickname_bytes = stdscr.getstr(h - 2, 2 + len(prompt), 30)
                nickname = nickname_bytes.decode('utf-8').strip()
                if nickname:
                    set_camera_nickname(camera_name, nickname)
                    display_name = nickname
                    # Redraw with new name
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    timestamp = datetime.now().strftime("%H:%M:%S") if last_refresh_time > 0 else ""
                    status = f"Renamed to '{nickname}'" if timestamp else f"Renamed to '{nickname}'"
                    draw_feed_view(stdscr, display_name, status, image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)
                else:
                    # Cancelled - restore instructions
                    draw_feed_view(stdscr, display_name, "Rename cancelled", image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)
            finally:
                curses.noecho()
                curses.curs_set(0)
                stdscr.timeout(100)  # Restore non-blocking

        elif key == ord('d'):  # Arm/Disarm (sync module - system wide)
            if sync_module:
                action = "Disarm" if is_armed else "Arm"
                if show_confirm_dialog(stdscr, f"{action} system?"):
                    h, w = stdscr.getmaxyx()
                    stdscr.addstr(3, w // 2 - 15, f"{action}ing system...".ljust(40), curses.A_DIM)
                    stdscr.refresh()
                    try:
                        new_state = not is_armed
                        await sync_module.async_arm(new_state)
                        is_armed = new_state  # Update local state on success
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
                    # Cancelled - redraw
                    sys.stdout.write('\033_Ga=d\033\\')
                    sys.stdout.flush()
                    draw_feed_view(stdscr, display_name, "Cancelled", image_displayed, auto_refresh, is_armed)
                    if image_bytes and image_displayed:
                        display_image(stdscr, image_bytes)
            else:
                logger.error(f"Could not find sync module for camera {camera_name}")
                h, w = stdscr.getmaxyx()
                stdscr.addstr(3, w // 2 - 15, "Error: No sync module found".ljust(40), curses.A_DIM)
                stdscr.refresh()

        elif key == curses.KEY_RESIZE:
            # Terminal resized - clear graphics and redraw
            sys.stdout.write('\033_Ga=d\033\\')
            sys.stdout.flush()
            timestamp = datetime.now().strftime("%H:%M:%S") if last_refresh_time > 0 else ""
            status = f"Last refresh: {timestamp}" if timestamp else ""
            draw_feed_view(stdscr, display_name, status, image_displayed, auto_refresh, is_armed)
            # Redisplay image if we have one
            if image_bytes and image_displayed:
                display_image(stdscr, image_bytes)

        elif key == ord('r'):  # Manual refresh
            # Check debounce
            elapsed = time.time() - last_refresh_time
            if last_refresh_time > 0 and elapsed < min_manual_interval:
                remaining = int(min_manual_interval - elapsed)
                h, w = stdscr.getmaxyx()
                status = f"Wait {remaining}s before refreshing"
                stdscr.addstr(3, w // 2 - len(status) // 2, status.ljust(40), curses.A_DIM)
                stdscr.refresh()
                continue

            # Full refresh with snap_picture - keep old image visible
            image_bytes = await refresh_camera_snapshot(
                stdscr, controller, camera, camera_name
            )

            if image_bytes:
                last_refresh_time = time.time()
                timestamp = datetime.now().strftime("%H:%M:%S")
                # Clear old image right before displaying new one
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
                    # Check for button clicks
                    button_positions = get_feed_button_positions(stdscr)
                    for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                        if y_start <= my <= y_end and x_start <= mx < x_end:
                            if btn_key == 'q':
                                # Back - clear graphics and return
                                sys.stdout.write('\033_Ga=d\033\\')
                                sys.stdout.flush()
                                return True
                            elif btn_key == 'r':
                                # Refresh - same as 'r' key
                                elapsed = time.time() - last_refresh_time
                                if last_refresh_time > 0 and elapsed < min_manual_interval:
                                    remaining = int(min_manual_interval - elapsed)
                                    h, w = stdscr.getmaxyx()
                                    status = f"Wait {remaining}s before refreshing"
                                    stdscr.addstr(3, w // 2 - len(status) // 2, status.ljust(40), curses.A_DIM)
                                    stdscr.refresh()
                                else:
                                    image_bytes = await refresh_camera_snapshot(
                                        stdscr, controller, camera, camera_name
                                    )
                                    if image_bytes:
                                        last_refresh_time = time.time()
                                        timestamp = datetime.now().strftime("%H:%M:%S")
                                        sys.stdout.write('\033_Ga=d\033\\')
                                        sys.stdout.flush()
                                        draw_feed_view(stdscr, display_name, f"Refreshed at {timestamp}", True, auto_refresh, is_armed)
                                        success, fallback_path = display_image(stdscr, image_bytes)
                                        if success:
                                            image_displayed = True
                            elif btn_key == 'a':
                                # Toggle auto-refresh
                                auto_refresh = not auto_refresh
                                h, w = stdscr.getmaxyx()
                                status = "Auto-refresh ON (60s)" if auto_refresh else "Auto-refresh OFF"
                                title = f"═══ {display_name.upper()} ═══"
                                if auto_refresh:
                                    title += " [AUTO]"
                                stdscr.addstr(1, w // 2 - len(title) // 2, title.ljust(50), curses.A_BOLD)
                                stdscr.addstr(3, w // 2 - len(status) // 2, status.ljust(40), curses.A_DIM)
                                stdscr.refresh()
                            elif btn_key == 'l':
                                # Launch live stream
                                h, w = stdscr.getmaxyx()
                                stdscr.addstr(3, w // 2 - 15, "Launching live stream...".ljust(40), curses.A_DIM)
                                stdscr.refresh()
                                success = await launch_live_stream(camera, camera_name)
                                if success:
                                    stdscr.addstr(3, w // 2 - 15, "Live stream recording to clips/".ljust(40), curses.A_DIM)
                                else:
                                    stdscr.addstr(3, w // 2 - 15, "Failed to launch live stream".ljust(40), curses.A_DIM)
                                stdscr.refresh()
                            elif btn_key == 'n':
                                # Rename - need to handle input mode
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
                            elif btn_key == 'd':
                                # Arm/Disarm (sync module - system wide)
                                if sync_module:
                                    action = "Disarm" if is_armed else "Arm"
                                    if show_confirm_dialog(stdscr, f"{action} system?"):
                                        h, w = stdscr.getmaxyx()
                                        stdscr.addstr(3, w // 2 - 15, f"{action}ing system...".ljust(40), curses.A_DIM)
                                        stdscr.refresh()
                                        try:
                                            new_state = not is_armed
                                            await sync_module.async_arm(new_state)
                                            is_armed = new_state  # Update local state on success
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
                            break
            except curses.error:
                pass

        await asyncio.sleep(0.1)


async def run_tui_curses(stdscr):
    """Main async entry point for curses UI."""
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, -1, -1)
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    stdscr.nodelay(1)  # Non-blocking input
    stdscr.timeout(100)  # 100ms polling

    # Check if we have credentials, if not show login screen
    config = load_config()
    saved_creds = await load_credentials()

    if not config or not config.get("username") or not saved_creds:
        # No credentials - show login screen
        stdscr.clear()
        h, w = stdscr.getmaxyx()
        msg = "No Blink account configured."
        stdscr.addstr(h // 2 - 1, w // 2 - len(msg) // 2, msg)
        hint = "Press Enter to login, or Esc to exit."
        stdscr.addstr(h // 2 + 1, w // 2 - len(hint) // 2, hint, curses.A_DIM)
        stdscr.refresh()

        stdscr.nodelay(0)
        while True:
            key = stdscr.getch()
            if key == ord('\n') or key == 10:
                success, _ = await run_login_screen(stdscr)
                if not success:
                    return
                break
            elif key == 27:  # Escape
                return

        stdscr.nodelay(1)
        stdscr.timeout(100)

    controller = BlinkController()

    # Animated connecting message
    connect_task = asyncio.create_task(controller.connect())
    dots = 0
    while not connect_task.done():
        stdscr.clear()
        dot_string = "." * ((dots % 3) + 1)
        stdscr.addstr(0, 0, f"Connecting to Blink{dot_string}   ")
        stdscr.addstr(1, 0, "(Ctrl+C to cancel)")
        stdscr.refresh()
        dots += 1
        await asyncio.sleep(0.3)

    connected = await connect_task

    if not connected:
        stdscr.clear()
        h, w = stdscr.getmaxyx()
        err_msg = controller.last_error or "Failed to connect to Blink."
        stdscr.addstr(h // 2 - 1, max(0, w // 2 - len(err_msg) // 2), err_msg[:w - 1])
        hint = "Press Enter to login again, or Esc to exit."
        stdscr.addstr(h // 2 + 1, w // 2 - len(hint) // 2, hint, curses.A_DIM)
        stdscr.refresh()

        stdscr.nodelay(0)
        while True:
            key = stdscr.getch()
            if key == ord('\n') or key == 10:
                success, _ = await run_login_screen(stdscr)
                if success:
                    # Retry connection
                    stdscr.nodelay(1)
                    stdscr.timeout(100)
                    connect_task = asyncio.create_task(controller.connect())
                    dots = 0
                    while not connect_task.done():
                        stdscr.clear()
                        stdscr.addstr(0, 0, f"Connecting to Blink{'.' * ((dots % 3) + 1)}   ")
                        stdscr.refresh()
                        dots += 1
                        await asyncio.sleep(0.3)
                    connected = await connect_task
                    if connected:
                        break
                    else:
                        stdscr.clear()
                        err_msg = controller.last_error or "Still failed to connect."
                        stdscr.addstr(h // 2 - 1, max(0, w // 2 - len(err_msg) // 2), err_msg[:w - 1])
                        stdscr.addstr(h // 2 + 1, w // 2 - len(hint) // 2, hint, curses.A_DIM)
                        stdscr.refresh()
                        stdscr.nodelay(0)
            elif key == 27:  # Escape
                await controller.disconnect()
                return

        if not connected:
            await controller.disconnect()
            return

    cameras = controller.get_cameras()

    if not cameras:
        stdscr.clear()
        stdscr.addstr(0, 0, "No cameras found. Press any key to exit.")
        stdscr.refresh()
        stdscr.nodelay(0)  # Wait for keypress
        stdscr.getch()
        await controller.disconnect()
        return

    # Read motion alerts state from config (daemon handles actual monitoring)
    motion_enabled = get_motion_alerts_enabled()

    selected_index = 0
    camera_list = list(cameras.keys())

    # Calculate box position for mouse clicks (matches draw_camera_list)
    h, w = stdscr.getmaxyx()
    box_width = min(40, w - 4)
    box_x = w // 2 - box_width // 2
    box_y = 4  # Adjusted for motion indicator

    try:
        while True:
            draw_camera_list(stdscr, cameras, selected_index, motion_enabled)

            key = stdscr.getch()

            selected_camera = None

            if key == ord('q'):
                break
            elif key == curses.KEY_UP or key == ord('k'):
                selected_index = max(0, selected_index - 1)
            elif key == curses.KEY_DOWN or key == ord('j'):
                selected_index = min(len(camera_list) - 1, selected_index + 1)
            elif key == ord('\n') or key == 10:
                # Selection made - launch feed view
                selected_camera = camera_list[selected_index]
            elif key == curses.KEY_RESIZE:
                # Terminal resized - recalculate box position and redraw
                h, w = stdscr.getmaxyx()
                box_width = min(40, w - 4)
                box_x = w // 2 - box_width // 2
                # box_y stays at 3, box_height calculated in draw_camera_list
                # Redraw handled by next loop iteration
            elif key == ord('c'):
                # Download all clips
                downloaded = await download_all_clips(controller.blink, stdscr)
                # Brief pause to show completion message
                await asyncio.sleep(1)
            elif key == ord('v'):
                # Open clips view
                await run_clips_view(stdscr, controller)
            elif key == ord('m'):
                # Toggle motion alerts (persisted to config, daemon reads it)
                motion_enabled = not motion_enabled
                set_motion_alerts_enabled(motion_enabled)
            elif key == ord('l'):
                # Launch livestream for selected camera
                if camera_list:
                    camera_name = camera_list[selected_index]
                    camera = cameras[camera_name]
                    h, w = stdscr.getmaxyx()
                    stdscr.addstr(h - 1, w // 2 - 15, "Launching live stream...".ljust(40), curses.A_DIM)
                    stdscr.refresh()
                    await launch_live_stream(camera, camera_name)
                    stdscr.addstr(h - 1, w // 2 - 15, "Live stream recording to clips/".ljust(40), curses.A_DIM)
                    stdscr.refresh()
                    await asyncio.sleep(1)
            elif key == ord('L'):
                # Re-login to Blink account
                await controller.disconnect()
                success, _ = await run_login_screen(stdscr)
                if success:
                    # Reconnect with new credentials
                    controller = BlinkController()
                    stdscr.clear()
                    stdscr.addstr(0, 0, "Reconnecting...")
                    stdscr.refresh()
                    connected = await controller.connect()
                    if connected:
                        cameras = controller.get_cameras()
                        camera_list = list(cameras.keys())
                        selected_index = 0
                    else:
                        h, w = stdscr.getmaxyx()
                        err_msg = controller.last_error or "Reconnect failed!"
                        stdscr.addstr(h // 2, max(0, w // 2 - len(err_msg) // 2), err_msg[:w - 1])
                        stdscr.refresh()
                        await asyncio.sleep(2)
            elif key == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()

                    # Check for button clicks first
                    button_positions = get_button_positions(stdscr)
                    button_clicked = None
                    for label, x_start, x_end, btn_key, y_start, y_end in button_positions:
                        if y_start <= my <= y_end and x_start <= mx < x_end:
                            button_clicked = btn_key
                            break

                    if button_clicked == 'q':
                        break  # Quit
                    elif button_clicked == 'l':
                        # Launch livestream
                        if camera_list:
                            camera_name = camera_list[selected_index]
                            camera = cameras[camera_name]
                            h, w = stdscr.getmaxyx()
                            stdscr.addstr(h - 1, w // 2 - 15, "Launching live stream...".ljust(40), curses.A_DIM)
                            stdscr.refresh()
                            await launch_live_stream(camera, camera_name)
                            await asyncio.sleep(1)
                    elif button_clicked == 'm':
                        # Toggle motion alerts (persisted to config, daemon reads it)
                        motion_enabled = not motion_enabled
                        set_motion_alerts_enabled(motion_enabled)
                    elif button_clicked == 'v':
                        # Open clips view
                        await run_clips_view(stdscr, controller)
                    elif button_clicked is None:
                        # Check if click is within camera list area
                        item_start_y = box_y + 2
                        clicked_index = my - item_start_y
                        if 0 <= clicked_index < len(camera_list):
                            # Check if click is within box x bounds
                            if box_x + 2 <= mx < box_x + box_width - 2:
                                selected_index = clicked_index
                                selected_camera = camera_list[selected_index]
                except curses.error:
                    pass

            # Launch feed view if camera selected
            if selected_camera:
                camera = cameras[selected_camera]
                return_to_list = await run_feed_view(stdscr, controller, selected_camera, camera)
                if not return_to_list:
                    break  # User chose to quit entirely

            await asyncio.sleep(0.1)
    finally:
        await controller.disconnect()


async def run_list_cameras():
    """Print camera list to stdout (non-curses mode)."""
    controller = BlinkController()

    print("Connecting to Blink...")
    connected = await controller.connect()

    if not connected:
        print(f"\n{controller.last_error or 'Failed to connect to Blink.'}")
        await controller.disconnect()
        return

    cameras = controller.get_cameras()
    print(f"\nFound {len(cameras)} camera(s):")
    for name in cameras:
        print(f"  - {name}")

    await controller.disconnect()


async def run_background_mode():
    """Run in background mode - motion monitoring without TUI."""
    import signal

    controller = BlinkController()
    shutdown_requested = False

    def handle_signal(signum, frame):
        nonlocal shutdown_requested
        shutdown_requested = True
        stop_motion_polling()

    # Set up signal handlers
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    print("Blink Motion Monitor")
    print("=" * 40)
    print("Connecting to Blink...")

    # Connection with retry
    max_retries = 5
    retry_delay = 5

    for attempt in range(max_retries):
        connected = await controller.connect()
        if connected:
            break
        if controller.last_error and "2FA" in controller.last_error:
            # Retrying won't help; 2FA needs a human to run blink-login.py.
            break
        if attempt < max_retries - 1:
            print(f"Connection failed. Retry {attempt + 2}/{max_retries} in {retry_delay}s...")
            logger.warning(f"Connection failed, retry {attempt + 2}/{max_retries}")
            await asyncio.sleep(retry_delay)
            retry_delay *= 2  # Exponential backoff

    if not connected:
        print(controller.last_error or "Failed to connect after multiple attempts. Exiting.")
        logger.error(f"Failed to connect to Blink: {controller.last_error}")
        await controller.disconnect()
        return

    cameras = controller.get_cameras()
    camera_names = [get_camera_nickname(name) for name in cameras.keys()]

    print(f"Connected! Monitoring {len(cameras)} camera(s):")
    for name in camera_names:
        print(f"  - {name}")
    print(f"\nLogs: {LOG_FILE}")
    print("Press Ctrl+C to stop.\n")

    logger.info(f"Background mode started. Monitoring: {', '.join(camera_names)}")

    # Motion alert callback
    async def on_motion_detected(camera_name):
        """Handle motion detection in background mode."""
        # Check if motion alerts are enabled in config
        if not get_motion_alerts_enabled():
            logger.debug(f"Motion detected but alerts disabled: {camera_name}")
            return

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        nickname = get_camera_nickname(camera_name)
        print(f"[{timestamp}] Motion detected: {nickname}")
        logger.info(f"Motion detected: {nickname}")

        # Find camera object and launch livestream
        camera = None
        for name, cam in cameras.items():
            if name == camera_name or cam.name == camera_name:
                camera = cam
                break

        if camera:
            # Check stream cooldown from config (shared across TUI and daemon)
            time_since_stream = time.time() - get_last_stream_time()
            if time_since_stream < MANUAL_STREAM_COOLDOWN:
                logger.info(f"Skipping motion alert - stream cooldown ({int(MANUAL_STREAM_COOLDOWN - time_since_stream)}s remaining)")
                return

            print(f"[{timestamp}] Launching livestream for {nickname}...")
            logger.info(f"Launching livestream for {nickname}")
            await launch_live_stream(camera, camera_name)

    # Start motion polling
    motion_task = asyncio.create_task(motion_poll_task(controller.blink, on_motion_detected))

    # Heartbeat logging
    heartbeat_interval = 300  # 5 minutes
    last_heartbeat = time.time()

    try:
        while not shutdown_requested:
            await asyncio.sleep(1)

            # Heartbeat
            if time.time() - last_heartbeat >= heartbeat_interval:
                logger.info(f"Motion monitor active. Cameras: {len(cameras)}")
                last_heartbeat = time.time()

    finally:
        print("\nShutting down...")
        logger.info("Motion monitor stopping")
        stop_motion_polling()
        motion_task.cancel()
        try:
            await motion_task
        except asyncio.CancelledError:
            pass
        await controller.disconnect()
        print("Motion monitor stopped.")
        logger.info("Motion monitor stopped")


def main_curses(stdscr):
    """Curses wrapper entry point."""
    asyncio.run(run_tui_curses(stdscr))


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Blink camera TUI with motion alerts",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  blink-control.py              Start interactive TUI
  blink-control.py --background Run motion monitor in background
  blink-control.py --list       List available cameras
        """
    )
    parser.add_argument(
        "--background", "-b",
        action="store_true",
        help="Run in background mode (motion alerts only, no TUI)"
    )
    parser.add_argument(
        "--list-cameras", "--list", "-l",
        action="store_true",
        help="List available cameras and exit"
    )

    args = parser.parse_args()

    try:
        if args.list_cameras:
            asyncio.run(run_list_cameras())
        elif args.background:
            asyncio.run(run_background_mode())
        else:
            curses.wrapper(main_curses)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
