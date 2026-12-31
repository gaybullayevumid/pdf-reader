# Changelog

All notable changes to PDF Reader are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [2.1.0 for Linux] - 2027-01-01

### Changed
- **New interface in the style of current Ubuntu.** The Linux app now uses GTK 4 and libadwaita: document tabs, one
  header bar, a bottom bar for page, zoom and view, a grid of covers on Home, and a settings dialog. It follows the
  system's light or dark style and accent color, and adapts to narrow windows.
- Pages are drawn by the graphics card, with kinetic scrolling, pinch zoom and sharp text at fractional scaling.
- Ubuntu 24.04 or newer is required. Settings, library, bookmarks and highlights are kept.

## [2.0.2 for Linux] - 2026-12-31

### Added
- **Linux: everything the Windows app got since 1.2.0.** Tabs, find in document, side pane (thumbnails, contents,
  notes), bookmarks and highlights, text selection and links, single / continuous / two page view, rotation, night mode,
  printing, the new library with search and "Continue reading", and the same keyboard shortcuts (they also work with a
  Cyrillic keyboard layout).

### Fixed
- Linux: the Home page showed raw text keys such as `home.welcome` instead of text.
- Linux: the app icon was damaged and did not show in the menu.
- Linux: the light theme had no effect when Ubuntu itself was set to dark.
- Linux: zooming with Ctrl + wheel keeps the point under the pointer in place.

## [2.0.2] - 2026-12-10

### Fixed
- **Highlights no longer pile up.** Highlighting text that is partly highlighted already now makes one highlight
  covering both instead of a second, darker one on top; highlighting text that is fully highlighted removes the
  highlight. Pressing Ctrl+H (or the button) twice quickly no longer saves the same highlight twice, and a trailing
  space caught by the selection is left out.

## [2.0.1] - 2026-12-10

### Changed
- **Highlight works both ways.** Select highlighted text and choose Highlight (or press Ctrl+H) to remove the
  highlight; the right-click menu then offers "Remove highlight". The hint shown without a selection explains how.

## [2.0.0] - 2026-12-10

### Changed
- **New reading view.** A Windows 11 style command bar: side pane, file name and favorite star on the left; page
  stepping, page number, zoom box (50–400%, Fit width, Fit page) in the middle; Find, Highlight, Bookmark, Rotate,
  Print, Share and Full screen on the right. On narrow windows these move into the "More" menu.
- **Tabs in the title bar.** Open documents are tabs next to a pinned Home tab, which opens the library.
- **Library redesign.** Left navigation (Home, Recent, Favorites, Bookmarks & notes, All PDFs, Settings), a
  search box (Ctrl+K) and Open PDF on every page, a "Continue reading" card, recent files as a grid of covers, and a
  drop zone for PDFs.
- **Shortcuts.** Ctrl+0 is now 100% and Ctrl+1 fits the width; search the library with Ctrl+K.
- **Dark theme by default** for new installs; Light still works.

### Added
- **Find in document** (Ctrl+F): match counter, Enter / Shift+Enter (or F3) between matches, matches highlighted
  on the pages.
- **Side pane** (Ctrl+B) with Pages (thumbnails), Contents (the PDF's outline) and Notes (bookmarks and
  highlights).
- **Bookmarks** (Ctrl+D) and **highlights** (select text, then Ctrl+H), saved on this PC.
- **View modes** in the new status bar: single page, continuous and two pages side by side.
- **Night mode**: page colors are inverted for reading in the dark.
- **Rotate** (Ctrl+R), **Print** (Ctrl+P), **Share**, Show in folder and Copy file path.
- Status bar with the page number and reading progress.
- A document reopens with its last page, zoom, view mode and rotation.

## [1.9.1] - 2026-12-10

### Fixed
- **Light strip after full screen, again.** The strip across the top of the window could still appear after leaving
  full screen. The title bar is now put back once the window has settled, and Windows redraws the frame.

## [1.9.0] - 2026-12-09

### Changed
- **Distraction-free full screen.** With a document open, full screen (F11) now shows only the pages: the title bar,
  navigation bar, tabs, viewer toolbar and page list are hidden. Press F11 or Esc to bring them back.

### Fixed
- **Light strip after full screen.** Leaving full screen no longer leaves a white strip across the top of the window.

## [1.8.1] - 2026-11-27

### Changed
- **Wider library search.** The search box in the title bar is now at least 360 px wide (up to 560 px), so it no
  longer looks cramped next to the rest of the window.

## [1.8.0] - 2026-11-27

### Added
- **Reading progress.** Every book on Home and in the library shows the page you stopped at, the page count and how
  much of it you have read, with a progress bar (for example *Page 12 of 240 · 5%*). It appears once a book has been
  opened in the viewer.

## [1.7.0] - 2026-11-27

### Added
- **Page list.** A sidebar on the left of the viewer shows a thumbnail of every page. It follows the page you are
  reading, and clicking a thumbnail (or moving through the list with the arrow keys) jumps to that page. The button
  next to Back shows or hides it, and the choice is remembered.

## [1.6.0] - 2026-11-19

### Added
- **Clickable links.** Web and e-mail links in a PDF open in the default browser or mail app, and links inside the
  document (such as a table of contents) jump to their page and position. The pointer turns into a hand over a
  link and a tooltip shows where a web link goes. Dragging from a link still selects text; on touch screens a tap
  follows the link. Other kinds of links (`file:`, `javascript:` and the like) are ignored for safety.

## [1.5.1] - 2026-11-14

### Fixed
- **Settings no longer stretch across the window in full screen.** The settings cards now sit in a centered column
  of at most 950 px with balanced margins (narrower margins on small windows), so the page looks the same in a
  normal window, maximized and in full screen.

## [1.5.0] - 2026-11-14

### Changed
- **Top navigation instead of the sidebar.** Home, Recent files, All PDFs, Favorites and Bookmarks now sit in a
  horizontal Fluent navigation bar under the title bar, with *Open PDF*, *Full screen* and *Settings* on the right.
  The reading area gets the full window width. On narrow windows the entries that don't fit move into a `…` menu.
- The document tab bar is always shown (even with no file open) and its selected tab merges into the content
  surface. Switching pages still never closes a tab, and each tab keeps its page, zoom and scroll position.
- The viewer's own *Open* and *Full screen* buttons were removed: the navigation bar has them while reading too.

### Added
- **Search** in the title bar (Ctrl+Space): finds library PDFs by file name as you type; Enter opens the best match.

### Fixed
- *Install and restart* installed the update found when the app started, even if a newer release had been
  published while the app stayed open. It now checks again just before downloading and installs the newest one.

## [1.4.1] - 2026-11-14

### Fixed
- **In-app updates could fail silently.** A copy of the app that hung while exiting (no window, files still
  locked) made the installer's "close the applications" step fail; in a silent update that prompt defaults to
  *Abort*, so the update rolled back and was offered again. The installer now closes the app itself: during an
  in-app update it asks every running copy to close (open tabs and window state are saved) and ends any that is
  still running after 10 seconds; an interactive install only ends copies stuck without a window.
- The app now ends for certain after starting an update, instead of relying on the window framework's exit.
- The installer writes a log (`%TEMP%\PdfReader-Update\install.log`) so a failed update can be diagnosed.
- The update check uses the repository's current address (`pdf-reader`) instead of a redirect from the old name.

## [1.4.0] - 2026-11-14

### Added
- **Tabs**: every opened PDF gets a tab under the title bar (file name, PDF icon, close button; `+` opens more).
  Opening a file that is already open switches to its tab. Switching is instant and each tab keeps its page,
  zoom and scroll position. The sidebar pages (Home, Recent, All PDFs, Favorites, Bookmarks, Settings) never
  close tabs: clicking a tab brings its document back. Closing the active tab shows its neighbour, like a browser.
  Tabs scroll when there are many and can be reordered by dragging. Shortcuts: `Ctrl+W` / `Ctrl+F4` close,
  `Ctrl+Tab` / `Ctrl+Shift+Tab` switch.
- **Session restore**: open tabs, the tab in front and each tab's reading position are saved
  (`session.json` next to the database) and come back on the next start. Only the tab in front loads right away;
  the others load when first shown. Files that no longer exist are skipped.

### Changed
- Opening several files at once opens all of them (previously only the first). Hidden tabs free their page
  bitmaps; at most 5 documents stay loaded, older ones reopen at their saved position when shown again.

## [1.3.0] - 2026-11-14

### Added
- **Text selection**: drag over a page with the mouse or pen to select text, across pages too (the view scrolls
  when the pointer leaves it); double-click selects a word, Shift+click extends the selection. `Ctrl+C` or the
  right-click menu copies, `Ctrl+A` selects all. The cursor turns into an I-beam over text. Text is read with
  PdfPig on demand, off the UI thread; scanned pages without a text layer cannot be selected.

### Changed
- Very long documents scroll 1:1 with the mouse wheel and keyboard: the page canvas is a window that slides along
  the document instead of a compressed scroll range, with a scroll bar that spans the whole document. Page frames
  are recycled, so memory stays flat however many pages are scrolled past.
- The page number box widens for documents with many pages.

### Fixed
- Shortcut tooltips (`Ctrl++`, `F11`) no longer pop up over the pages while scrolling.
- Home, End, Page Up and Page Down jump correctly in very long documents.

## [1.2.0] - 2026-11-06

### Added
- **Languages**: English, Uzbek (O‘zbekcha) and Russian (Русский). Every user-facing string is translated, including
  navigation, toolbars, tooltips, dialogs, notifications, error messages, empty states and accessibility names.
  The language is chosen in Settings, applies instantly without a restart and is remembered. On first start the
  Windows display language is used when it is supported, otherwise English. Dates and sizes follow the language.
- **Window state**: the window's size, position, maximized and full screen state are saved and restored on the next
  start. State is written shortly after every change, so it also survives a crash. Saved bounds are validated
  against the connected displays, so a window never opens off-screen.
- **Full screen**: `F11` or the toolbar toggles it, `Esc` leaves it; a switch in Settings stays in sync.
- **Settings** reorganised into *Appearance*, *Language*, *Window & Display* and *About*, with options to remember
  the window state and to reset the window layout.
- **In-app updates**: checks GitHub Releases on start (can be turned off) and from Settings → About, shows an update
  bar, then downloads the installer, verifies its SHA-256 checksum, installs it silently and restarts the app.
- Minimum window size (640 × 420) so the layout never breaks.
- Unit tests (`tests/PdfReader.Tests`) for language resolution, translation completeness, window placement,
  settings persistence and release parsing.

### Changed
- Pages use the full available width instead of a fixed centered column, and the sidebar collapses automatically
  in narrow windows. Settings cards place their control under the text when there is not enough room.
- The reader hides the empty application toolbar and shows its own bar with *Open PDF* and *Full screen*.
- Version is defined once, in `PdfReader.csproj`; the installer script receives it from `installer/build.ps1`.

### Fixed
- Full screen (and maximized) state was not saved, so the app always started in a normal window.
- The sidebar *Settings* entry kept the Windows display language, and its accessible name was not translated.
- The password dialog could fail on a very fast start when the page was not yet attached to the window.

## [1.1.0] - 2026-11-06

### Added
- Working PDF viewer: continuous scrolling, lazy page rendering, zoom, page jump, keyboard navigation,
  password-protected PDFs and last-page restore. Handles very long documents and very large pages.
- Opening PDFs from the file picker, drag and drop, the library, the command line and *Open with*.
- New application icon and an Inno Setup installer with an optional portable ZIP.

### Changed
- Project renamed to **PDF Reader** and moved to the repository root.

## [1.0.0] - 2026-11-06

### Added
- First release: application shell with sidebar navigation, library (recent files, favorites), light/dark theme
  and settings.
