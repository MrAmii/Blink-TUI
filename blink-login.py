#!/usr/bin/env python3
"""Out-of-band Blink login.

Run this from a plain terminal BEFORE launching the TUI (blink-control.py)
or the motion daemon. It performs the full auth flow, including any 2FA PIN
prompt, and writes ~/.config/blink/credentials.json on success.

This exists as a separate command because the TUI runs under curses, which
owns the terminal (raw mode, no echo) while active -- a 2FA prompt started
from inside it has nowhere to go. Authenticating here, first, avoids that
entirely.
"""

import asyncio
import getpass
import sys
from pathlib import Path

from aiohttp import ClientSession
from blinkpy.blinkpy import Blink
from blinkpy.auth import Auth, BlinkTwoFARequiredError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blink_tui.config import (
    CREDENTIALS_FILE,
    load_config,
    save_config,
    load_credentials,
    save_credentials,
)


async def main():
    config = load_config() or {}
    saved_creds = await load_credentials()

    if saved_creds and saved_creds.get("username"):
        print(f"Using saved credentials for {saved_creds['username']}")
        auth_data = saved_creds
        username = saved_creds["username"]
    else:
        username = config.get("username") or input("Blink email: ").strip()
        password = config.get("password") or getpass.getpass("Blink password: ")
        auth_data = {"username": username, "password": password}

    session = ClientSession()
    try:
        blink = Blink(session=session)
        blink.auth = Auth(auth_data, session=session)

        try:
            started = await blink.start()
        except BlinkTwoFARequiredError:
            print("2FA verification required. Check your phone/email for the PIN.")
            pin = input("Enter PIN: ").strip()
            if not pin:
                print("No PIN entered. Aborting.")
                return 1

            if not await blink.auth.complete_2fa_login(pin):
                print("2FA verification failed.")
                return 1

            print("2FA verified.")
            started = await blink.start()

        if not started or not blink.available:
            print(
                "Login failed. Check the email/password in "
                "~/.config/blink/config.json or ~/.config/blink/credentials.json "
                "and try again."
            )
            return 1

        await save_credentials(blink)

        config["username"] = username
        if "password" in auth_data:
            config["password"] = auth_data["password"]
        save_config(config)

        print(f"Login successful. Credentials saved to {CREDENTIALS_FILE}")
        return 0
    finally:
        await session.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
