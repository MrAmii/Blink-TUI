"""Login screen for Blink authentication.

Interactive login flow with:
- Email input
- Password input (masked)
- 2FA PIN entry when required
- Credential persistence
"""

import asyncio
import curses

from aiohttp import ClientSession
from blinkpy.blinkpy import Blink
from blinkpy.auth import Auth
from blinkpy.auth import BlinkTwoFARequiredError

from .widgets import draw_box
from ..config import load_config, save_config, save_credentials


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
