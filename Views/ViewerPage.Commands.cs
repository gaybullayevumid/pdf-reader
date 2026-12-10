using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Printing;
using PdfReader.Core;
using PdfReader.Localization;
using PdfReader.Models;
using PdfReader.Services;
using Windows.ApplicationModel.DataTransfer;
using Windows.Data.Pdf;
using Windows.Graphics.Printing;
using Windows.Storage;
using Windows.Storage.Streams;
using Windows.System;

namespace PdfReader.Views;

/// <summary>
/// The command bar and status bar commands: favorite, bookmarks, highlights, rotation, printing, sharing,
/// full screen, view modes and night mode.
/// </summary>
public sealed partial class ViewerPage
{
    private readonly IAnnotationService _annotations = App.Services.GetRequiredService<IAnnotationService>();
    private readonly IWindowStateService _windowState = App.Services.GetRequiredService<IWindowStateService>();
    private readonly List<Bookmark> _bookmarks = [];
    private readonly Dictionary<int, List<Highlight>> _highlights = [];
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _hintTimer;

    private void InitializeCommands()
    {
        AddAccelerator(VirtualKey.D, () => _ = ToggleBookmarkAsync());
        AddAccelerator(VirtualKey.H, () => _ = HighlightSelectionAsync());
        AddAccelerator(VirtualKey.R, Rotate);
        AddAccelerator(VirtualKey.P, () => _ = PrintAsync());
        // Ctrl+B works before a document has loaded too, so it is not tied to the document.
        var pane = new KeyboardAccelerator { Key = VirtualKey.B, Modifiers = VirtualKeyModifiers.Control };
        pane.Invoked += (_, e) => { ToggleSidePane(); e.Handled = true; };
        KeyboardAccelerators.Add(pane);

        _hintTimer = DispatcherQueue.CreateTimer();
        _hintTimer.Interval = TimeSpan.FromSeconds(5);
        _hintTimer.IsRepeating = false;
        _hintTimer.Tick += (_, _) => HintBar.IsOpen = false;
        FillZoomBox();
    }

    /// <summary>A short message under the command bar that goes away by itself.</summary>
    private void ShowHint(string key, InfoBarSeverity severity = InfoBarSeverity.Informational)
    {
        HintBar.Severity = severity;
        HintBar.Message = Loc.Get(key);
        HintBar.IsOpen = true;
        _hintTimer?.Stop();
        _hintTimer?.Start();
    }

    // ---------------------------------------------------------------- favorite

    private async void OnFavoriteToggle(object sender, RoutedEventArgs e)
    {
        var value = FavoriteToggle.IsChecked == true;
        UpdateFavoriteGlyph();
        try
        {
            await _recent.SetFavoriteAsync(_path, value);
            App.Services.GetRequiredService<IDocumentOpener>().NotifyLibraryChanged();
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to set favorite for {Path}", _path);
            FavoriteToggle.IsChecked = !value;
            UpdateFavoriteGlyph();
        }
    }

    private void UpdateFavoriteGlyph()
    {
        var on = FavoriteToggle.IsChecked == true;
        FavoriteGlyph.Glyph = on ? "" : "";
        Loc.SetToolTip(FavoriteToggle, on ? "viewer.unfavorite" : "viewer.favorite");
        Loc.SetAutomationName(FavoriteToggle, on ? "viewer.unfavorite" : "viewer.favorite");
    }

    // ---------------------------------------------------------------- bookmarks and highlights

    private async Task LoadAnnotationsAsync()
    {
        try
        {
            var bookmarks = await _annotations.GetBookmarksAsync(_path);
            var highlights = await _annotations.GetHighlightsAsync(_path);
            if (_closed) return;
            _bookmarks.Clear();
            _bookmarks.AddRange(bookmarks);
            _highlights.Clear();
            foreach (var group in highlights.GroupBy(h => h.Page)) _highlights[group.Key] = group.ToList();
            RefreshNotes();
            UpdateBookmarkToggle();
            RedrawSelection();
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to load bookmarks and highlights of {Path}", _path);
        }
    }

    private void UpdateBookmarkToggle()
    {
        var marked = _bookmarks.Any(b => b.Page == _currentPage);
        BookmarkToggle.IsChecked = marked;
        Loc.SetLabel(BookmarkToggle, marked ? "viewer.removeBookmark" : "viewer.bookmark");
        Loc.SetToolTip(BookmarkToggle, marked ? "viewer.removeBookmark.tip" : "viewer.bookmark.tip");
    }

    private void OnBookmarkToggle(object sender, RoutedEventArgs e) => _ = ToggleBookmarkAsync();

    /// <summary>Bookmarks the current page, or removes its bookmark.</summary>
    private async Task ToggleBookmarkAsync()
    {
        if (_doc is null) return;
        var page = _currentPage;
        try
        {
            if (_bookmarks.FirstOrDefault(b => b.Page == page) is { } existing)
            {
                await _annotations.RemoveBookmarkAsync(existing.Id);
                _bookmarks.Remove(existing);
            }
            else
            {
                _bookmarks.Add(await _annotations.AddBookmarkAsync(_path, page, Loc.Format("viewer.page", page + 1)));
                ShowHint("viewer.bookmarkAdded", InfoBarSeverity.Success);
            }
            App.Services.GetRequiredService<IDocumentOpener>().NotifyLibraryChanged();
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to change the bookmark of page {Page}", page + 1);
        }
        UpdateBookmarkToggle();
        RefreshNotes();
    }

    private async Task RemoveBookmarkAsync(long id)
    {
        try
        {
            await _annotations.RemoveBookmarkAsync(id);
            _bookmarks.RemoveAll(b => b.Id == id);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to remove bookmark {Id}", id);
        }
        UpdateBookmarkToggle();
        RefreshNotes();
    }

    private void OnHighlight(object sender, RoutedEventArgs e) => _ = HighlightSelectionAsync();

    private bool _highlighting; // a save is running; a second Ctrl+H or click must not save the same text again

    /// <summary>
    /// Highlights the selected text, one highlight per page. Highlights never pile up: if the selection is already
    /// highlighted it removes those highlights (Highlight works as a toggle); otherwise the selection and the
    /// highlights it touches become one.
    /// </summary>
    private async Task HighlightSelectionAsync()
    {
        if (_doc is null || _highlighting) return;
        if (!HasSelection || _text is not { } text)
        {
            ShowHint("viewer.highlight.hint");
            return;
        }

        _highlighting = true;
        var removed = false;
        try
        {
            var pieces = new List<SelectionPiece>();
            for (var page = SelectionStart.Page; page <= SelectionEnd.Page; page++)
                if (SelectionPieceOf(page, await text.GetAsync(page)) is { } piece) pieces.Add(piece);
            _hasSelection = false; // the selection is used up now, so a repeated command finds nothing to save
            RedrawSelection();
            if (pieces.Count == 0 || text != _text) return;

            if (pieces.All(p => HighlightRules.Covers(p.Touched.Select(h => (h.Start, h.End)), p.Range)))
            {
                foreach (var highlight in pieces.SelectMany(p => p.Touched)) await RemoveHighlightAsync(highlight);
                removed = true;
            }
            else
            {
                foreach (var piece in pieces)
                {
                    var (start, end) = HighlightRules.Merge(piece.Touched.Select(h => (h.Start, h.End)), piece.Range);
                    var content = piece.Text.GetText(start, end).Trim().ReplaceLineEndings(" ");
                    foreach (var old in piece.Touched) await RemoveHighlightAsync(old);
                    var saved = await _annotations.AddHighlightAsync(_path, piece.Page, start, end, content);
                    if (!_highlights.TryGetValue(piece.Page, out var list)) _highlights[piece.Page] = list = [];
                    list.Add(saved);
                    DrawHighlights(piece.Page);
                }
            }
            App.Services.GetRequiredService<IDocumentOpener>().NotifyLibraryChanged();
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to change a highlight");
        }
        finally
        {
            _highlighting = false;
        }

        RefreshNotes();
        if (removed) ShowHint("viewer.highlight.removed", InfoBarSeverity.Success);
    }

    private sealed record SelectionPiece(int Page, PageText Text, (int Start, int End) Range, List<Highlight> Touched);

    /// <summary>
    /// The selected glyphs of a page without blank glyphs at either end (a drag often catches a trailing space),
    /// and the saved highlights they touch; null when nothing but blanks is selected there.
    /// </summary>
    private SelectionPiece? SelectionPieceOf(int page, PageText pageText)
    {
        if (SelectedRange(page) is not { } range) return null;
        var start = Math.Clamp(range.Start, 0, pageText.Count);
        var end = Math.Clamp(range.End, 0, pageText.Count);
        while (start < end && string.IsNullOrWhiteSpace(pageText.GetText(start, start + 1))) start++;
        while (end > start && string.IsNullOrWhiteSpace(pageText.GetText(end - 1, end))) end--;
        if (end <= start) return null;

        var touched = _highlights.TryGetValue(page, out var list)
            ? list.Where(h => HighlightRules.Overlaps((h.Start, h.End), (start, end))).ToList()
            : [];
        return new SelectionPiece(page, pageText, (start, end), touched);
    }

    /// <summary>True when everything selected is already highlighted (pages whose text is not loaded count as not).</summary>
    private bool IsSelectionHighlighted()
    {
        if (!HasSelection || _text is not { } text) return false;
        var any = false;
        for (var page = SelectionStart.Page; page <= SelectionEnd.Page; page++)
        {
            if (text.TryGet(page) is not { } pageText) return false;
            if (SelectionPieceOf(page, pageText) is not { } piece) continue;
            if (!HighlightRules.Covers(piece.Touched.Select(h => (h.Start, h.End)), piece.Range)) return false;
            any = true;
        }
        return any;
    }

    /// <summary>The saved highlight under a point, if any.</summary>
    private Highlight? HighlightAt(Windows.Foundation.Point scrollerPoint)
    {
        if (_text is null || _tops.Length == 0) return null;
        var (page, x, y) = HitPage(scrollerPoint);
        if (!_highlights.TryGetValue(page, out var list) || _text.TryGet(page) is not { } pageText) return null;
        return list.FirstOrDefault(h => pageText.Highlight(h.Start, h.End).Any(b => b.Contains(x, y)));
    }

    private async Task RemoveHighlightAsync(Highlight highlight)
    {
        try
        {
            await _annotations.RemoveHighlightAsync(highlight.Id);
            if (_highlights.TryGetValue(highlight.Page, out var list))
            {
                list.RemoveAll(h => h.Id == highlight.Id);
                if (list.Count == 0) _highlights.Remove(highlight.Page);
            }
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to remove highlight {Id}", highlight.Id);
        }
        DrawHighlights(highlight.Page);
        RefreshNotes();
    }

    // ---------------------------------------------------------------- view

    private void OnRotate(object sender, RoutedEventArgs e) => Rotate();

    /// <summary>Turns every page a quarter clockwise; the page being read stays in view.</summary>
    private void Rotate()
    {
        if (_doc is null || CaptureState() is not { } state) return;
        ApplyView(state with { Rotation = (_rotation + 90) % 360, PageFraction = 0 });
        RestartSaveTimer();
    }

    private void OnViewModeClick(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is not string tag || !Enum.TryParse<ViewMode>(tag, out var mode)) return;
        SetViewMode(mode);
    }

    private void SetViewMode(ViewMode mode)
    {
        if (_doc is null || CaptureState() is not { } state)
        {
            UpdateViewModeButtons();
            return;
        }
        // A new layout is refitted to the window: one page at a time fits the whole page, the other modes fit the
        // width (two pages side by side at a fixed zoom would rarely fit), unless the reader chose "Fit page".
        // Fit page that single page mode chose by itself does not carry over to the other modes.
        var fitPage = mode == ViewMode.SinglePage || (state.FitPage && _mode != ViewMode.SinglePage);
        ApplyView(state with
        {
            Mode = mode,
            Page = PageLayout.RowStart(state.Page, mode),
            PageFraction = 0,
            FitPage = fitPage,
            FitWidth = !fitPage,
        });
        RestartSaveTimer();
    }

    /// <summary>The three view mode buttons act as one choice.</summary>
    private void UpdateViewModeButtons()
    {
        SinglePageToggle.IsChecked = _mode == ViewMode.SinglePage;
        ContinuousToggle.IsChecked = _mode == ViewMode.Continuous;
        TwoPagesToggle.IsChecked = _mode == ViewMode.TwoPages;
    }

    private void OnNightToggle(object sender, RoutedEventArgs e)
    {
        var night = NightToggle.IsChecked == true;
        _settings.NightMode = night;
        SetNight(night);
    }

    private void SetNight(bool night)
    {
        _night = night;
        NightToggle.IsChecked = night;
        _markerBrush = null;
        if (_doc is null) return;
        RerenderAll();
        RefreshThumbnails();
        RedrawSelection();
    }

    private void OnFullScreen(object sender, RoutedEventArgs e) => _windowState.ToggleFullScreen();

    // ---------------------------------------------------------------- file

    private void OnOpenLocation(object sender, RoutedEventArgs e)
    {
        try
        {
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("explorer.exe", $"/select,\"{_path}\"")
            {
                UseShellExecute = true,
            });
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Could not show {Path} in File Explorer", _path);
        }
    }

    private void OnCopyPath(object sender, RoutedEventArgs e)
    {
        var package = new DataPackage();
        package.SetText(_path);
        Clipboard.SetContent(package);
        ShowHint("viewer.pathCopied", InfoBarSeverity.Success);
    }

    private void OnCloseDocument(object sender, RoutedEventArgs e) => CloseRequested?.Invoke(this, EventArgs.Empty);

    private static IntPtr WindowHandle() =>
        WinRT.Interop.WindowNative.GetWindowHandle(App.Services.GetRequiredService<IWindowProvider>().Window);

    // ---------------------------------------------------------------- share

    private void OnShare(object sender, RoutedEventArgs e)
    {
        if (_doc is null) return;
        try
        {
            var hwnd = WindowHandle();
            var manager = DataTransferManagerInterop.GetForWindow(hwnd);
            manager.DataRequested += OnShareRequested;
            DataTransferManagerInterop.ShowShareUIForWindow(hwnd);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Could not show the share window");
            ShowHint("viewer.share.failed", InfoBarSeverity.Warning);
        }
    }

    private async void OnShareRequested(DataTransferManager sender, DataRequestedEventArgs args)
    {
        sender.DataRequested -= OnShareRequested; // one request per click
        var deferral = args.Request.GetDeferral();
        try
        {
            var file = await StorageFile.GetFileFromPathAsync(_path);
            args.Request.Data.Properties.Title = file.Name;
            args.Request.Data.SetStorageItems([file]);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Could not share {Path}", _path);
            args.Request.FailWithDisplayText(Loc.Get("viewer.share.failed"));
        }
        finally
        {
            deferral.Complete();
        }
    }

    // ---------------------------------------------------------------- print

    private const double PrintPreviewWidth = 900;
    private const double PrintWidth = 1700;

    private PrintDocument? _printDocument;
    private IPrintDocumentSource? _printSource;
    private PrintManager? _printManager;
    private Windows.Foundation.Size _printPageSize = new(816, 1056); // Letter at 96 DPI until the printer says otherwise

    private void OnPrint(object sender, RoutedEventArgs e) => _ = PrintAsync();

    /// <summary>Shows the Windows print dialog for the whole document, with a preview of every page.</summary>
    private async Task PrintAsync()
    {
        if (_doc is null || _printManager is not null) return; // already showing the dialog
        if (!PrintManager.IsSupported())
        {
            ShowHint("viewer.print.unsupported", InfoBarSeverity.Warning);
            return;
        }

        try
        {
            _printDocument = new PrintDocument();
            _printSource = _printDocument.DocumentSource;
            _printDocument.Paginate += OnPrintPaginate;
            _printDocument.GetPreviewPage += OnPrintPreviewPage;
            _printDocument.AddPages += OnPrintAddPages;

            var hwnd = WindowHandle();
            _printManager = PrintManagerInterop.GetForWindow(hwnd);
            _printManager.PrintTaskRequested += OnPrintTaskRequested;
            await PrintManagerInterop.ShowPrintUIForWindowAsync(hwnd);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Could not show the print dialog");
            ShowHint("viewer.print.failed", InfoBarSeverity.Warning);
            EndPrint();
        }
    }

    private void OnPrintTaskRequested(PrintManager sender, PrintTaskRequestedEventArgs args)
    {
        var source = _printSource;
        var task = args.Request.CreatePrintTask(System.IO.Path.GetFileNameWithoutExtension(_path), request => request.SetSource(source));
        task.Completed += (_, _) => DispatcherQueue.TryEnqueue(EndPrint);
    }

    private void EndPrint()
    {
        if (_printManager is not null) _printManager.PrintTaskRequested -= OnPrintTaskRequested;
        _printManager = null;
        if (_printDocument is not null)
        {
            _printDocument.Paginate -= OnPrintPaginate;
            _printDocument.GetPreviewPage -= OnPrintPreviewPage;
            _printDocument.AddPages -= OnPrintAddPages;
        }
        _printDocument = null;
        _printSource = null;
    }

    private void OnPrintPaginate(object sender, PaginateEventArgs e)
    {
        var description = e.PrintTaskOptions.GetPageDescription(0);
        if (description.PageSize.Width > 0 && description.PageSize.Height > 0) _printPageSize = description.PageSize;
        _printDocument?.SetPreviewPageCount(PageCount, PreviewPageCountType.Final);
    }

    private async void OnPrintPreviewPage(object sender, GetPreviewPageEventArgs e)
    {
        var printDocument = _printDocument;
        if (printDocument is null) return;
        try
        {
            var element = await BuildPrintPageAsync(e.PageNumber - 1, PrintPreviewWidth);
            if (element is not null && printDocument == _printDocument) printDocument.SetPreviewPage(e.PageNumber, element);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Failed to preview page {Page} for printing", e.PageNumber);
        }
    }

    private async void OnPrintAddPages(object sender, AddPagesEventArgs e)
    {
        var printDocument = _printDocument;
        if (printDocument is null) return;
        try
        {
            for (var i = 0; i < PageCount && printDocument == _printDocument; i++)
                if (await BuildPrintPageAsync(i, PrintWidth) is { } element) printDocument.AddPage(element);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to prepare pages for printing");
        }
        finally
        {
            printDocument.AddPagesComplete();
        }
    }

    /// <summary>A page rendered for the printer, scaled to fit the paper, in normal (not night) colors.</summary>
    private async Task<UIElement?> BuildPrintPageAsync(int index, double pixelWidth)
    {
        if (_doc is not { } doc || index < 0 || index >= PageCount) return null;
        var size = _baseSizes[index];
        using var stream = new InMemoryRandomAccessStream();
        using (var page = doc.GetPage((uint)index))
        {
            await page.RenderToStreamAsync(stream, new PdfPageRenderOptions
            {
                DestinationWidth = (uint)pixelWidth,
                DestinationHeight = (uint)Math.Max(1, Math.Round(pixelWidth * size.Height / size.Width)),
            });
        }
        var bitmap = new BitmapImage();
        stream.Seek(0);
        await bitmap.SetSourceAsync(stream);
        return new Grid
        {
            Width = _printPageSize.Width,
            Height = _printPageSize.Height,
            Children = { new Image { Source = bitmap, Stretch = Microsoft.UI.Xaml.Media.Stretch.Uniform } },
        };
    }
}
