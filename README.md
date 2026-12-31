<p align="center">
  <img src="Assets/icon-1024.png" alt="PDF Reader" width="128" />
</p>

<h1 align="center">PDF Reader</h1>

<p align="center">
  A fast, simple and good-looking PDF reader for Windows and Ubuntu.<br />
  Windows: WinUI 3 · .NET 10 — Linux: GTK 4 · libadwaita · Poppler
</p>

---

## Screenshots

<p align="center">
  <img src="docs/images/viewer-light.png" alt="Reading a PDF in the light theme" width="820" />
</p>

<table>
  <tr>
    <td align="center"><img src="docs/images/viewer-dark.png" alt="Dark theme" /><br /><sub><b>Dark theme</b></sub></td>
    <td align="center"><img src="docs/images/home-light.png" alt="Home and recent files" /><br /><sub><b>Home and recent files</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/settings-light.png" alt="Settings" /><br /><sub><b>Settings</b></sub></td>
    <td align="center"><img src="docs/images/settings-ru-dark.png" alt="Settings in Russian, dark theme" /><br /><sub><b>Instant language switch (Русский)</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/home-uz.png" alt="Home in Uzbek" /><br /><sub><b>O‘zbekcha</b></sub></td>
    <td align="center"><img src="docs/images/linux-viewer.png" alt="Linux version (GTK)" /><br /><sub><b>Linux version (GTK)</b></sub></td>
  </tr>
</table>

## Features

- **Open PDFs your way**: file picker (`Ctrl+O`), drag and drop, double-click, or *Open with → PDF Reader*.
- **Continuous reading**: pages are rendered only when needed, so documents with thousands of pages open quickly.
- **Tabs**: every PDF opens in a tab in the title bar; the pinned Home tab opens the library.
- **Zoom**: `Ctrl` + mouse wheel (zooms around the pointer), `Ctrl` + `+` / `-`, a zoom box with 50–400%, *Fit width* and *Fit page*.
- **Page navigation**: type a page number; `Home` / `End` / `PageUp` / `PageDown` / arrow keys / `Space` all work.
- **View modes**: single page, continuous, or two pages side by side; rotate pages with `Ctrl+R`.
- **Find in document** (`Ctrl+F`) with a match counter and the matches highlighted on the pages.
- **Side pane** (`Ctrl+B`): page thumbnails, the PDF's table of contents, and your notes.
- **Bookmarks and highlights**: bookmark a page with `Ctrl+D`; select text and press `Ctrl+H` (or **Highlight**) to
  highlight it. To remove a highlight, select it and press `Ctrl+H` again, right-click it → *Remove highlight*, or
  delete it under **Notes** in the side pane. Everything is saved on this PC.
- **Night mode**: inverts page colors for reading in the dark.
- **Print** (`Ctrl+P`) and **Share** with the Windows dialogs; *Show in folder* and *Copy file path* in the "…" menu.
- **Password-protected PDFs**: you are asked for the password when opening.
- **Library**: *Home* (continue reading, recent files), *Recent*, *Favorites*, *Bookmarks & notes* and *All PDFs*; search it with `Ctrl+K`.
- **Remembers where you stopped**: a document reopens on its last page, with the same zoom, view mode and rotation.
- **Three languages**: English, Uzbek (O‘zbekcha) and Russian (Русский). Switch in Settings and the whole app updates instantly, with no restart.
- **Remembers your window**: size, position, maximized and full screen state are restored on the next start, even after a crash.
- **Full screen**: `F11` (or the toolbar / Settings) shows only the pages; `F11` or `Esc` brings the bars back.
- **Dark and light themes** (dark by default; change it in Settings).
- **Updates**: the app checks GitHub Releases for a newer version and can download and install it for you (Settings → About).
- **Private by design**: documents are processed locally and nothing is uploaded.

## Linux

Download the Debian package (GTK 4, libadwaita and Poppler; Ubuntu 24.04 or newer) from the
[Linux 2.1.0 release](https://github.com/gaybullayevumid/pdf-reader/releases/tag/linux-v2.1.0):

```bash
sudo apt install ./pdf-reader_2.1.0_all.deb
```

It has the same features and keyboard shortcuts as the Windows app: tabs, find, side pane, bookmarks and highlights,
view modes, rotation, night mode, printing, the library, the three languages and full screen.
See [docs/PACKAGING-LINUX.md](docs/PACKAGING-LINUX.md) for building it and running it from source.

Differences: there is no *Share* command, the theme follows the system by default, the window position is not restored
(only its size), and the app does not update itself; install the newer `.deb` to upgrade.
Bookmarks and highlights are stored per computer and are not exchanged with the Windows app.

## Settings

Open **Settings** from the bottom of the library's left navigation (Home tab). Changes apply immediately and are saved automatically.

| Section | What you can do |
| --- | --- |
| **Appearance** | Dark (default), light, or follow Windows. |
| **Language** | Choose English, O‘zbekcha or Русский. On first start the app uses your Windows display language if it is one of these, otherwise English. |
| **Window & Display** | Turn full screen on or off, choose whether the window size, position and full screen state are remembered, and reset the window layout. |
| **About** | Current version, *Check for updates*, and automatic update checks. |

## Keyboard shortcuts

| Keys | Action |
| --- | --- |
| `Ctrl+O` | Open a PDF |
| `Ctrl+K` | Search your PDFs |
| `Ctrl+W` / `Ctrl+Tab` | Close tab / next tab |
| `F11` | Toggle full screen |
| `Esc` | Leave full screen, close Find |
| `Ctrl` + mouse wheel, `Ctrl` + `+` / `-` | Zoom in / out |
| `Ctrl+0` / `Ctrl+1` | 100% / Fit width |
| `Ctrl+Up` / `Ctrl+Down` | Previous / next page |
| `Home` / `End` | First / last page |
| `PageUp` / `PageDown` / `Space` | Scroll one screen (turn the page in single page mode) |
| `Ctrl+F`, `Enter` / `Shift+Enter` | Find, next / previous match |
| `Ctrl+B` | Show or hide the side pane |
| `Ctrl+D` | Bookmark the page |
| `Ctrl+H` | Highlight the selected text, or remove its highlight |
| `Ctrl+R` | Rotate pages |
| `Ctrl+P` | Print |

## Installation

Download the latest version from the [Releases](../../releases) page:

| File | Description |
| --- | --- |
| `PDFReader-Setup-<version>.exe` | Installer (recommended). No administrator rights required. |
| `PDFReader-<version>-win-x64-portable.zip` | No installation: extract the archive and run `PdfReader.exe`. |

Requirements: Windows 10 (1809) or newer, 64-bit. No separate .NET or runtime installation is needed.

> Windows 11 does not allow apps to silently change the default PDF handler. To always open PDFs with this app:
> right-click a PDF → **Open with** → **Choose another app** → **PDF Reader** → **Always**.

## Building from source

You will need:

- Windows 10/11
- [.NET 10 SDK](https://dotnet.microsoft.com/download)
- *(for the installer)* [Inno Setup 6 or 7](https://jrsoftware.org/isdl.php)

```powershell
# build
dotnet build -p:Platform=x64

# run
dotnet run -p:Platform=x64

# run and open a PDF
.\bin\x64\Debug\net10.0-windows10.0.26100.0\win-x64\PdfReader.exe "C:\path\file.pdf"
```

### Tests

```powershell
dotnet test tests\PdfReader.Tests
```

The tests cover the UI-independent logic: language selection, the translation files (every key present in all
three languages, matching placeholders, no unused or missing keys), window placement and settings persistence,
update-release parsing, page layout for the view modes, and text selection and search.

### Adding or changing text

All user-facing text lives in `Localization/Strings/{en,uz,ru}.json`. Use the key in XAML
(`loc:Loc.Text="settings.title"`) or in code (`Loc.Get("settings.title")`) and add it to all three files;
the tests fail if a key is missing, unused or untranslated.

To create the installer and the portable package, see [docs/PACKAGING.md](docs/PACKAGING.md).

## Project structure

```
.
├── PdfReader.csproj        # project (unpackaged, self-contained WinUI 3)
├── App.xaml(.cs)           # entry point, DI container, launch arguments
├── MainWindow.xaml(.cs)    # window: title bar tabs, library navigation, drag and drop
├── Views/                  # HomePage, LibraryPage, SettingsPage, ViewerPage (the reading view:
│                           #   .Selection, .PageList = side pane, .Find, .Commands)
├── ViewModels/             # MVVM (CommunityToolkit.Mvvm)
├── Services/               # opening files, tabs, navigation, theme, settings, library,
│                           #   bookmarks/highlights (AnnotationService), rendering (PdfRenderService)
├── Database/               # SQLite (library, reading position and view, bookmarks, highlights)
├── Core/                   # UI-independent logic: page layout, page text and search, settings file,
│                           #   window placement, release parsing
├── Localization/           # Loc (XAML helper), language list, string catalog, Strings/*.json
├── Models/ · Converters/
├── Assets/                 # icons
├── tests/PdfReader.Tests/  # xUnit tests
├── installer/              # Inno Setup script and build.ps1
├── linux/                  # the Ubuntu app (Python, GTK 4 + libadwaita + Poppler), its tests and build-deb.sh
└── docs/                   # documentation
```

PDF rendering uses Windows' built-in `Windows.Data.Pdf`, so no extra native libraries are required. Text
selection, search, links and the table of contents come from [PdfPig](https://github.com/UglyToad/PdfPig).

User data (database, `settings.json`, logs) is stored in `%LOCALAPPDATA%\PdfReader`.

## Icon

The icon is drawn by `installer/make_icon.py` (requires Pillow):

```powershell
pip install pillow
python installer\make_icon.py
```
