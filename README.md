# TikTok Content Manager

A local Windows desktop application for bulk TikTok video downloading, caption,
emoji and hashtag extraction, and automatic file organisation. Everything runs
on your computer: no cloud hosting, no remote database.

## Requirements

- Windows 10/11
- Python 3.11 or newer (developed on 3.13)
- FFmpeg: uses `ffmpeg` on PATH if present, otherwise the binary bundled by `imageio-ffmpeg`

## Setup

```powershell
cd D:\TikTokContentManager
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Build the Windows app

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This runs the tests, builds `dist\TikTokContentManager\TikTokContentManager.exe`, runs the
packaged app's self-test and creates `dist\TikTokContentManager-<version>-win64.zip`.
Add `-Network` to the command to include one real download in the self-test.
If Inno Setup 6 or 7 is installed, it also creates `dist\TikTokContentManager-Setup-<version>.exe`:
a normal Windows installer (Start menu, optional desktop icon, uninstall from Settings → Apps,
no administrator rights needed). Uninstalling keeps your videos and library database.
Inno Setup 7 is free for non-commercial use only; version 6 is free for commercial use as well.

To use it on another Windows PC, copy the zip, extract it anywhere (for example
`Documents\TikTokContentManager`) and run `TikTokContentManager.exe`. Python is not
needed. Keep the `_internal` folder next to the exe. To check an installation:

```powershell
.\TikTokContentManager.exe --self-test report.txt --network
```

## Where data is stored

| What | Running from source | Packaged .exe |
| --- | --- | --- |
| Database + logs | `data\` in the project | `%LOCALAPPDATA%\TikTokContentManager\` |
| Downloaded videos | `downloads\` in the project (change in Settings) | `%USERPROFILE%\TikTok_Content_Manager\downloads\` |

## Project structure

```
app.py                  entry point
config/                 paths, defaults, logging, Tcl/Tk venv fix
database/               SQLite schema, queries, data models
modules/                file manager, FFmpeg thumbnails, downloader, queue, caption/emoji/hashtag extractors
services/               business logic; providers/ = authorized video sources
ui/                     main window, theme, pages/, components/
tests/                  pytest suite
packaging/              PyInstaller spec, build script, icon generator
```

## Development status

| Phase | Status |
| --- | --- |
| 1. Project setup | Done |
| 2. Desktop UI | Done |
| 3. Database | Done: schema v2 with migrations, full CRUD, parameterized queries |
| 4. Video downloader | Done: yt-dlp provider, background queue, pause/resume/cancel/retry, duplicate detection |
| 5. Profile bulk downloader | Done: discover public videos, All/100/300/500/Custom, manual ticks, paging |
| 6. Content extraction | Done: caption, emojis, hashtags, thumbnail, metadata.json per video |
| 7. Video library | Done: in-app preview player, captions/hashtags, search, filters, sorting, paging, file management |
| 8. Testing | Done: 70 automated tests incl. 300-item queue, duplicates, persistence, restart |
| 9. Packaging (PyInstaller) | Done: windowed one-folder .exe with icon, bundled FFmpeg, built-in self-test |

## How downloading works

1. Paste links on **Video Downloader** and select **Add to queue**, then **Start downloads**.
2. Up to *Maximum concurrent downloads* (Settings) run at once, in background threads.
3. Each video is saved and recorded in SQLite. By default (**Settings → File layout →
   Numbered videos per creator**) videos are numbered in download order, named after
   their caption, with the extra files kept out of sight in a hidden `_info` folder:

   ```
   downloads\
   └── @creator_name\
       ├── 1_Maybe she will get a girl next time🤣.mp4
       ├── 2_Plot twist😂 #grandma #family.mp4
       └── _info\                       (hidden)
           └── 1_Maybe she will get a girl next time🤣\
               ├── caption.txt      original caption, exactly as published
               ├── emojis.txt       one emoji per line
               ├── hashtags.txt     one #hashtag per line
               ├── thumbnail.jpg    creator's cover image (or a frame grabbed with FFmpeg)
               └── metadata.json    source metadata + extracted fields
   ```

   Numbers continue from the highest one already in the creator's folder, so nothing is
   overwritten. The other layout, **One folder per video**, saves
   `@creator_name\2026-11-28_<videoID>\video.mp4` with the same five files beside it.
   If writing the content files fails, the video is still saved; use
   **Settings → Rebuild content files** to recreate them. Videos downloaded by older
   versions get their content files automatically at startup.
4. Pause keeps the partial file, so Resume continues where it stopped. Closing the app
   mid-download does the same; the items continue next time you start.
5. Videos already in the library are skipped when *Duplicate detection* is on.

Downloads use yt-dlp's standard requests only (no browser impersonation, cookies or
login). If TikTok refuses requests — usually temporary rate limiting after many
downloads — items are marked **Failed** with the reason; wait and select **Retry**.

## Video library

- Click a thumbnail to open the **preview**: the video plays muted inside the app
  (space = play/pause, drag the bar to seek), next to the full caption, hashtags, emojis
  and details. **Play with sound** opens it in your normal video player.
- Search captions, creators or video IDs. Type `#tag` to find an exact hashtag, or click
  a hashtag in the preview.
- Filter by creator, date and missing files; sort by newest, oldest, largest or creator.
  24 videos per page.
- **Delete** asks whether to delete the files too or only remove the library entry.
  **Clean up missing** removes entries whose files were moved or deleted outside the app
  (it never deletes files).

## Profile bulk downloading

1. On **Profile Bulk Downloader**, paste `https://www.tiktok.com/@username` and select **Discover videos**.
   The first 30 public videos are listed, newest first.
2. Choose **All / 100 / 300 / 500 / Custom** and select **Select** — more videos are fetched
   only as needed (**Stop loading** cancels), or tick videos by hand. **Load more** fetches the next 30.
3. Select **Add selected to queue**; downloads start on the Video Downloader queue.

The total is shown when TikTok reports it. If the profile can't be read (private,
rate-limited, or the source changes), the reason is shown and you can import video
URLs manually instead.

## Responsible use

Only download content you own or have permission to use, and follow TikTok's
Terms of Service. The application only accesses publicly available content
and never bypasses login, privacy settings, CAPTCHAs or rate limits.
