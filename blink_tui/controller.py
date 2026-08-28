"""Blink API controller.

Wraps blinkpy library to provide:
- Authentication and session management
- Camera listing and access
- Snapshot and livestream control
- Arm/disarm operations
"""

import logging

from aiohttp import ClientSession
from blinkpy.blinkpy import Blink
from blinkpy.auth import Auth
from blinkpy.auth import BlinkTwoFARequiredError

from .config import (
    CONFIG_FILE,
    CREDENTIALS_FILE,
    load_config,
    save_config,
    load_credentials,
    save_credentials,
)

logger = logging.getLogger(__name__)


class BlinkController:
    def __init__(self):
        self.blink = None
        self.session = None
        self.last_error = None

    async def connect(self):
        """Connect to Blink API with authentication.

        Never prompts for input: this may run under curses (TUI) or headless
        (daemon), neither of which has anywhere for an interactive prompt to
        go. If 2FA re-verification is required, this fails with last_error
        set and the caller must run blink-login.py (a separate, out-of-band
        terminal command) to complete verification, then retry.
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
                    "terminal, then restart."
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
