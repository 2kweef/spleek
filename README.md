# spleek

A small Spotify remote that lives **inside your Windows taskbar**.

![Taskbar player](screenshots/taskbar.png)

| Player | Search | Setup |
|---|---|---|
| ![Player](screenshots/player.png) | ![Search](screenshots/search.png) | ![Setup](screenshots/setup.png) |

<sub>Screenshots are rendered from the app with sample data. Fonts look slightly different on Windows.</sub>

## Features

- Taskbar player with album art, song, artist, skip, play/pause and volume
- Play, pause, seek, shuffle, repeat and device picker
- Your playlists, with a filter
- Search songs, artists, albums and playlists
- Add to queue and see what's up next
- Tray icon, optional start with Windows

## Requirements

- Windows 11
- **Spotify Premium**
- Spotify open on a device (it can be minimised to the tray). spleek is a remote; it doesn't play audio itself.

## Install

1. Download `spleek.zip` from [Releases](../../releases/latest).
2. Right-click it > **Extract All**, and keep the folder somewhere permanent.
3. Open the `spleek` folder and run `spleek.exe`. The app isn't code-signed, so Windows SmartScreen may warn you: **More info > Run anyway**.

No Python needed. To start it with Windows, right-click the tray icon > **Start with Windows**.

## Connect your Spotify (once)

Spotify limits how many people can share one developer app, so everyone creates their own. It's free with Premium and takes a couple of minutes.

1. Open the [Spotify developer dashboard](https://developer.spotify.com/dashboard) and create an app. Tick **Web API**.
2. Add this redirect URI exactly: `http://127.0.0.1:8765/callback`
3. Save, copy the **Client ID**, paste it into spleek and press **Connect**.

You never need the client secret.

## Using it

- **Taskbar player:** drag it left or right. Click the song name to open the full window. Right-click to hide it.
  It starts at the far left, so turn off **Widgets** in Taskbar settings.
- **Tray icon:** click to open, middle-click to play/pause, right-click for options.
- **In the window:** Space plays/pauses, Esc hides.

## Known limitations

- Windows has no official way to put a player in the taskbar. spleek docks its window inside it, so a Windows update could break this.
- Main taskbar only. It can cover icons, so drag it to an empty space.
- With auto-hide on, it may linger briefly as the taskbar slides away.
- Tested on a single Windows 11 PC. Windows 10 is untested.

If the taskbar player doesn't appear, open an issue and attach `%APPDATA%\spleek\dock.log`.

## Privacy

spleek talks only to Spotify. Your login tokens are stored unencrypted in `%APPDATA%\spleek\config.json`; never share that file. To remove spleek, turn off Start with Windows, quit it, then delete its folder and `%APPDATA%\spleek`. You can also revoke access from your Spotify account page.

## Run or build from source

Needs Python 3.10+.

```
pip install -r requirements.txt
pythonw run.pyw
```

`install.bat` builds and installs it locally.

## Licence and credits

MIT. Built with [PySide6 / Qt](https://doc.qt.io/qtforpython/) (LGPL).

spleek is an independent project and is not affiliated with or endorsed by Spotify. Spotify is a trademark of Spotify AB.
