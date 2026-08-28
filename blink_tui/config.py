"""Configuration and credentials management.

Handles:
- Config file loading/saving (~/.config/blink/config.json)
- Blink credentials storage (~/.config/blink/credentials.json)
- Camera nicknames
- Motion alert settings
- Clip save directory preferences
"""

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# Directory paths
CONFIG_DIR = Path.home() / ".config" / "blink"
CONFIG_FILE = CONFIG_DIR / "config.json"
CREDENTIALS_FILE = CONFIG_DIR / "credentials.json"
CACHE_DIR = Path.home() / ".cache" / "blink"
LOG_DIR = CACHE_DIR
SNAPSHOT_FILE = CACHE_DIR / "snapshot.jpg"
CLIPS_DIR = CACHE_DIR / "clips"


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
