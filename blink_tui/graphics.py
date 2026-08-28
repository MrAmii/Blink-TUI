"""Kitty graphics protocol implementation.

Provides terminal image display for Kitty-compatible terminals:
- Kitty graphics protocol detection
- Image encoding and transmission
- Display positioning and sizing
- Image area clearing
"""

import base64
import curses
import logging
import os
import sys
from io import BytesIO

from .config import CACHE_DIR, SNAPSHOT_FILE

logger = logging.getLogger(__name__)

# Optional PIL import
try:
    from PIL import Image as PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


def is_kitty_graphics_supported():
    """Check if terminal supports Kitty graphics protocol.

    Returns True if running directly in Kitty or Ghostty (not through tmux/screen).
    """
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
