# Milestone 2: Packaging & Distribution

## Goal
Make blink-tui easily installable for any Linux user via GitHub with a simple one-liner.

## Success Criteria
- [ ] GitHub repo at github.com/???/blink-tui
- [ ] `curl | bash` installer works on fresh system
- [ ] `pipx install` works
- [ ] `pip install` works
- [ ] Clear README with install instructions and screenshots
- [ ] Systemd service setup included in installer

## Phases

### Phase 9: Project Structure
**Goal**: Restructure code as proper Python package
- [ ] 09-01: Create package structure (blink_tui/, pyproject.toml, etc.)
- [ ] 09-02: Refactor blink-control.py into package modules
- [ ] 09-03: Create entry point and CLI interface

### Phase 10: Installer & Dependencies
**Goal**: Smart install script that handles all dependencies
- [ ] 10-01: Create install.sh with dependency checks
- [ ] 10-02: Add pipx/pip fallback logic
- [ ] 10-03: Systemd service installation option
- [ ] 10-04: Uninstall script

### Phase 11: Documentation & Release
**Goal**: GitHub-ready with clear docs
- [ ] 11-01: README with screenshots, install instructions, features
- [ ] 11-02: LICENSE file (MIT or similar)
- [ ] 11-03: Create GitHub repo and initial release
- [ ] 11-04: Test install on fresh system

## Dependencies
- Python 3.9+
- blinkpy
- aiohttp
- Pillow (for image handling)
- ffmpeg (for thumbnails/recording)
- mpv (for video playback)
- Kitty-compatible terminal (Kitty, Ghostty, etc.)

## Package Name
**blink-tui** - Available on PyPI and AUR

## Notes
- The app requires Kitty graphics protocol - should warn users if terminal doesn't support it
- Motion daemon requires systemd (Linux-only for now)
- Credentials stored in ~/.config/blink/
