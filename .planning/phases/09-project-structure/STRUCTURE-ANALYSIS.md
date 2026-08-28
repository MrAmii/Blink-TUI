# Structure Analysis: blink-control.py

## Current Issues

**Monolithic structure:** Single 2935-line file containing all functionality - UI, business logic, config, graphics, and CLI entry points mixed together.

**Problems with current approach:**
1. **Hard to test** - Can't unit test individual components
2. **Hard to maintain** - Finding code requires scrolling through 3k lines
3. **Circular import potential** - When split, need careful dependency ordering
4. **No reusability** - Can't import just the controller or config

## Function Inventory (by line number)

| Lines | Category | Functions |
|-------|----------|-----------|
| 52-82 | Graphics | `is_kitty_graphics_supported` |
| 83-156 | UI Widgets | `draw_box`, `draw_button`, `show_confirm_dialog` |
| 157-172 | UI Widgets | `draw_camera_item` |
| 173-340 | Graphics | `send_kitty_graphics`, `display_image`, `clear_image_area` |
| 360-450 | UI - Camera List | `draw_camera_list`, `get_button_positions` |
| 451-546 | Config | `load_config`, `save_config`, `get_camera_nickname`, etc. |
| 547-563 | Config | `save_credentials`, `load_credentials` |
| 564-768 | UI - Login | `draw_login_screen`, `run_login_screen` |
| 770-848 | Controller | `BlinkController` class |
| 849-990 | Clips | `generate_thumbnail`, `get_clip_thumbnail`, `get_local_clips` |
| 991-1154 | UI - Clips | `draw_clips_list`, `get_clips_button_positions`, `display_clip_thumbnails` |
| 1155-1550 | UI - Clips | `run_clips_view` |
| 1551-1795 | Clips | `download_all_clips`, `get_server_clip_ids`, `compare_clips`, `sync_clips` |
| 1796-1930 | Motion | `check_for_motion`, `motion_poll_task`, `stop_motion_polling` |
| 1932-2148 | UI - Feed | `draw_feed_view`, `get_feed_button_positions`, `launch_live_stream`, etc. |
| 2149-2517 | UI - Feed | `run_feed_view` |
| 2518-2890 | CLI | `run_tui_curses`, `run_list_cameras`, `run_background_mode` |
| 2891-2935 | CLI | `main_curses`, `main` |

## Proposed Module Structure

```
blink_tui/
├── __init__.py          # Package metadata (__version__, __author__)
├── __main__.py          # Entry point: python -m blink_tui
├── cli.py               # CLI parsing, run_tui_curses, run_background_mode
├── config.py            # All config/credential functions
├── controller.py        # BlinkController class
├── graphics.py          # Kitty graphics protocol functions
├── clips.py             # Clip management, thumbnails, sync
├── motion.py            # Motion detection and polling
└── ui/
    ├── __init__.py      # Public exports
    ├── widgets.py       # draw_box, draw_button, show_confirm_dialog
    ├── camera_list.py   # Camera list view
    ├── feed_view.py     # Feed view with livestream
    ├── clips_view.py    # Clips browser
    └── login.py         # Login screen
```

## Import Dependency Graph

```
                    ┌─────────────┐
                    │   config    │  (no dependencies)
                    └──────┬──────┘
                           │
         ┌─────────────────┼─────────────────┐
         │                 │                 │
         ▼                 ▼                 ▼
    ┌─────────┐      ┌───────────┐     ┌──────────┐
    │graphics │      │controller │     │  clips   │
    └────┬────┘      └─────┬─────┘     └────┬─────┘
         │                 │                 │
         │          ┌──────┴──────┐          │
         │          │             │          │
         ▼          ▼             ▼          ▼
    ┌─────────────────────────────────────────────┐
    │                 ui/widgets                   │
    └──────────────────┬──────────────────────────┘
                       │
    ┌──────────┬───────┼───────┬──────────┐
    ▼          ▼       ▼       ▼          ▼
┌────────┐ ┌──────┐ ┌──────┐ ┌───────┐ ┌────────┐
│ login  │ │camera│ │ feed │ │ clips │ │ motion │
│        │ │ list │ │ view │ │ view  │ │        │
└────────┘ └──────┘ └──────┘ └───────┘ └────────┘
                       │
                       ▼
                   ┌───────┐
                   │  cli  │  (imports all views)
                   └───────┘
```

## Migration Order

1. **config.py** - No internal dependencies, safe to move first
2. **graphics.py** - Only needs standard library
3. **controller.py** - Needs config
4. **clips.py** - Needs config (for CLIPS_DIR, CACHE_DIR)
5. **motion.py** - Needs config (for get_last_stream_time)
6. **ui/widgets.py** - Only needs curses
7. **ui/login.py** - Needs widgets, config, controller
8. **ui/camera_list.py** - Needs widgets, config
9. **ui/feed_view.py** - Needs widgets, graphics, config, controller
10. **ui/clips_view.py** - Needs widgets, graphics, clips, config
11. **cli.py** - Needs all of the above

## Potential Issues

1. **Curses stdscr passing** - Views take stdscr as parameter, should continue this pattern
2. **Global state** - `_motion_state` dict in motion.py needs to stay module-level
3. **Async considerations** - Many functions are async, imports need to handle this
4. **Optional dependencies** - PIL/pixcat may not be installed, need try/except imports

---
*Analysis completed: 2026-01-20*
