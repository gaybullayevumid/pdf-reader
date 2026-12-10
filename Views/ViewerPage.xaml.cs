using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using PdfReader.Core;
using PdfReader.Localization;
using PdfReader.Services;
using Windows.Data.Pdf;
using Windows.Foundation;
using Windows.Storage;
using Windows.Storage.Streams;
using Windows.System;

namespace PdfReader.Views;

/// <summary>
/// The reading view, built on Windows.Data.Pdf. Every page has a correctly sized placeholder so scrolling and page
/// jumps are exact; bitmaps are rendered only for pages near the viewport. Pages are laid out by
/// <see cref="PageLayout"/> for the current view mode, and can be rotated and shown in night colors.
/// One instance per open tab, hosted by MainWindow; <see cref="DocumentTabService"/> drives its lifecycle.
/// The rest of the view lives in partial files: selection, side pane, find and the command bar's commands.
/// </summary>
public sealed partial class ViewerPage : Page
{
    private const double PagePadding = 24;
    private const double PageGap = 12;
    private const double MinZoom = 0.1;
    private const double MaxZoom = 5;
    private const double MaxBitmapWidth = 3600;
    private const double MaxBitmapPixels = 16_000_000;
    private const double MaxBitmapHeight = 12_000;
    private const int KeepAround = 4;
    private const int PendingTimeoutMs = 250;
    private const double WheelStep = 120;

    private const int WrongPasswordHResult = unchecked((int)0x8007052B);

    private readonly IRecentFilesService _recent = App.Services.GetRequiredService<IRecentFilesService>();
    private readonly ILogger<ViewerPage> _logger = App.Services.GetRequiredService<ILogger<ViewerPage>>();
    private readonly Microsoft.UI.Dispatching.DispatcherQueueTimer _saveTimer;
    private readonly SemaphoreSlim _renderGate = new(2);

    private PdfDocument? _doc;
    private string _path = string.Empty;
    private Size[] _baseSizes = []; // page sizes as stored in the file, in DIPs at 100%
    private Size[] _sizes = []; // page sizes as displayed, after rotation
    private (double W, double H)[] _layoutSizes = [];
    private PageLayout? _layout;
    private double[] _tops = [];
    private Border?[] _frames = [];
    private int[] _renderedWidth = [];
    private int[] _generation = [];
    private readonly HashSet<int> _rendered = [];
    private readonly List<int> _evict = [];
    private readonly Stack<Border> _framePool = new();
    private double _zoom = 1;
    private double _total; // document height in DIPs
    private double _windowStart; // document offset of the top of the scrollable canvas (see ScrollWindow)
    private double? _pendingOffset; // target of a ChangeView that has not landed yet
    private long _pendingSince;
    private int _shownFrom;
    private int _shownTo = -1;
    private bool _fitWidth = true;
    private bool _fitPage;
    private ViewMode _mode = ViewMode.Continuous;
    private int _rotation; // 0, 90, 180 or 270, clockwise
    private bool _night;
    private int _currentPage;
    private bool _updatingBox;
    private bool _updatingBar;
    private string? _errorKey;
    private bool _suspended; // the tab is hidden
    private bool _closed; // the tab was closed; nothing may touch the document again
    private ViewState? _resumeState; // position to restore when the tab is shown again
    private static ThemeShadow? _pageShadow;

    /// <summary>Scroll position expressed in document DIPs.</summary>
    private double RealOffset => _pendingOffset ?? _windowStart + Scroller.VerticalOffset;

    private int PageCount => _tops.Length;

    public ViewerPage()
    {
        InitializeComponent();

        _saveTimer = DispatcherQueue.CreateTimer();
        _saveTimer.Interval = TimeSpan.FromSeconds(1);
        _saveTimer.IsRepeating = false;
        _saveTimer.Tick += (_, _) => SaveProgress();

        AddAccelerator(VirtualKey.Add, () => StepZoom(1.2));
        AddAccelerator((VirtualKey)187, () => StepZoom(1.2)); // Ctrl + '=' / '+'
        AddAccelerator(VirtualKey.Subtract, () => StepZoom(1 / 1.2));
        AddAccelerator((VirtualKey)189, () => StepZoom(1 / 1.2)); // Ctrl + '-'
        AddAccelerator(VirtualKey.Number0, () => SetFixedZoom(1));
        AddAccelerator(VirtualKey.NumberPad0, () => SetFixedZoom(1));
        AddAccelerator(VirtualKey.Number1, ApplyFitWidth);
        AddAccelerator(VirtualKey.NumberPad1, ApplyFitWidth);
        AddAccelerator(VirtualKey.Up, () => GoToRow(-1));
        AddAccelerator(VirtualKey.Down, () => GoToRow(1));
        // Ctrl+O (open), Ctrl+W (close tab) and F11 (full screen) are window-wide shortcuts handled by MainWindow.

        Pages.PointerWheelChanged += OnPagesWheel;
        KeyDown += OnKeyDown;
        // The scroller would handle Home/End/PageUp/PageDown itself, but it only knows the current window.
        Scroller.PreviewKeyDown += OnKeyDown;

        _night = _settings.NightMode;
        NightToggle.IsChecked = _night;
        InitializeSelection();
        InitializeCommands();
        InitializeFind();
        InitializeSidePane();
        ApplyPageListSetting();
        UpdateViewModeButtons();
    }

    private void AddAccelerator(VirtualKey key, Action action, VirtualKeyModifiers modifiers = VirtualKeyModifiers.Control)
    {
        var accelerator = new KeyboardAccelerator { Key = key, Modifiers = modifiers };
        accelerator.Invoked += (_, e) =>
        {
            if (_doc is null) return;
            action();
            e.Handled = true;
        };
        KeyboardAccelerators.Add(accelerator);
    }

    // ---------------------------------------------------------------- lifecycle (driven by the tab service)

    /// <summary>The reading position or zoom changed; raised at most about once a second.</summary>
    public event EventHandler? StateChanged;

    /// <summary>The document cannot be shown (e.g. the password prompt was cancelled), or the user closed it.</summary>
    public event EventHandler? CloseRequested;

    /// <summary>Starts loading a document, at <paramref name="view"/> or else the way it was last read.</summary>
    public void Open(string path, ViewState? view)
    {
        _path = path;
        TitleText.Text = System.IO.Path.GetFileName(_path);
        ToolTipService.SetToolTip(TitleText, _path);
        Loc.Service.LanguageChanged += OnLanguageChanged;
        _ = LoadAsync(view);
    }

    /// <summary>The tab was hidden: remember the position and free the page bitmaps, but keep the document open.</summary>
    public void Suspend()
    {
        if (_suspended || _closed) return;
        _resumeState = CaptureState();
        _suspended = true;
        _saveTimer.Stop();
        SaveProgress();
        EndDrag();
        ReleaseAllFrames();
    }

    /// <summary>The tab is shown again: restore the position once the viewer is back in the window.</summary>
    public void Resume()
    {
        if (!_suspended || _closed) return;
        _suspended = false;
        ApplyPageListSetting();
        if (_settings.NightMode != _night) SetNight(_settings.NightMode); // changed in another tab
        var state = _resumeState;
        _resumeState = null;
        RunWhenLoaded(() =>
        {
            if (state is not null) ApplyView(state);
            Scroller.Focus(FocusState.Programmatic); // so the keyboard scrolls the document right away
        });
    }

    /// <summary>The tab was closed: save the position and release everything the document holds.</summary>
    public void Close()
    {
        if (_closed) return;
        _saveTimer.Stop();
        SaveProgress();
        _closed = true;
        Loc.Service.LanguageChanged -= OnLanguageChanged;
        CancelSearch();
        ReleaseAllFrames();
        Pages.Children.Clear();
        _framePool.Clear();
        _doc = null;
        ClearPageList();
        CloseTextLayer();
    }

    /// <summary>The current position, zoom and view; null until the document is loaded.</summary>
    public ViewState? CaptureState()
    {
        if (_doc is null || _tops.Length == 0) return null;
        if (_suspended) return _resumeState;
        var top = RealOffset;
        var page = PageAt(top);
        var fraction = Math.Max(0, (top - _tops[page]) / Math.Max(1, PageHeight(page)));
        return new ViewState(page, fraction, _zoom, _fitWidth, Scroller.HorizontalOffset, _fitPage, _mode, _rotation);
    }

    private void ApplyView(ViewState view)
    {
        if (_doc is null || _suspended || _closed) return;
        _mode = Enum.IsDefined(view.Mode) ? view.Mode : ViewMode.Continuous;
        SetRotationSizes(((view.Rotation % 360) + 360) % 360 / 90 * 90);
        ApplyScrollMode();
        UpdateViewModeButtons();

        var page = Math.Clamp(view.Page, 0, PageCount - 1);
        _fitWidth = view.FitWidth && !view.FitPage;
        _fitPage = view.FitPage;
        _zoom = Math.Clamp(_fitPage ? FitPageZoom(page) : _fitWidth ? FitWidthZoom() : view.Zoom, MinZoom, MaxZoom);
        ReleaseAllFrames();
        LayoutPages();
        Pages.UpdateLayout();

        // At the very top of a page, keep the gap above it in view, as page jumps do.
        var offset = view.PageFraction > 0 ? _tops[page] + view.PageFraction * PageHeight(page) : PageStart(page);
        ScrollToOffset(offset, view.HorizontalOffset);
        SetCurrentPage(PageAt(RealOffset + Scroller.ViewportHeight / 3));
    }

    /// <summary>Runs an action after the viewer is in the window and has been laid out.</summary>
    private void RunWhenLoaded(Action action)
    {
        void Run() => DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () => action());
        if (IsLoaded) { Run(); return; }
        void OnLoaded(object s, RoutedEventArgs e) { Loaded -= OnLoaded; Run(); }
        Loaded += OnLoaded;
    }

    private void ReleaseAllFrames()
    {
        for (var i = _shownFrom; i <= _shownTo; i++) ReleaseFrame(i);
        _shownFrom = 0;
        _shownTo = -1;
    }

    // ---------------------------------------------------------------- loading

    private async Task LoadAsync(ViewState? view)
    {
        BusyRing.IsActive = true;
        try
        {
            await WaitUntilLoadedAsync();
            var file = await StorageFile.GetFileFromPathAsync(_path);
            var (doc, password) = await LoadDocumentAsync(file);
            if (_closed) return;
            if (doc is null)
            {
                CloseRequested?.Invoke(this, EventArgs.Empty);
                return;
            }

            var count = (int)doc.PageCount;
            if (count == 0) throw new InvalidDataException("The document has no pages.");

            var sizes = await Task.Run(() =>
            {
                var result = new Size[count];
                for (var i = 0; i < count; i++)
                {
                    using var page = doc.GetPage((uint)i);
                    result[i] = page.Size;
                }
                return result;
            });
            if (_closed) return;

            _doc = doc;
            OpenTextLayer(password);
            _baseSizes = sizes;
            SetRotationSizes(0);
            _renderedWidth = new int[count];
            _generation = new int[count];
            _frames = new Border?[count];
            _tops = new double[count];
            FillPageList();

            PageBox.Maximum = count;
            PageBox.Width = Math.Max(44, 24 + 9 * count.ToString().Length);
            PageCountText.Text = $"/ {count}";

            var info = await _recent.GetAsync(_path);
            if (_closed) return;
            FavoriteToggle.IsChecked = info?.IsFavorite == true;
            UpdateFavoriteGlyph();
            var start = view ?? info?.LastView ?? new ViewState();

            if (_suspended)
            {
                _resumeState = start; // the tab was hidden while loading; Resume applies it
            }
            else
            {
                ApplyView(start);
                UpdateVisible();
                Scroller.Focus(FocusState.Programmatic);
            }

            _ = LoadAnnotationsAsync();
            _ = LoadOutlineAsync();
            await _recent.UpdateProgressAsync(_path, Math.Clamp(start.Page, 0, count - 1), count);
        }
        catch (Exception ex) when (_closed)
        {
            _logger.LogDebug(ex, "Load of {Path} ended after its tab closed", _path);
        }
        catch (Exception ex)
        {
            _logger.LogError(ex, "Failed to open {Path}", _path);
            _errorKey = ex is FileNotFoundException or DirectoryNotFoundException or ArgumentException or UnauthorizedAccessException
                ? "viewer.error.access"
                : "viewer.error.invalid";
            ErrorBar.Message = Loc.Get(_errorKey);
            ErrorBar.IsOpen = true;
            _ = _recent.RemoveAsync(_path); // do not keep unopenable files in the library
        }
        finally
        {
            BusyRing.IsActive = false;
        }
    }

    /// <summary>
    /// Loads the document, asking for a password when it is encrypted, and returns the password that opened it
    /// (the text layer needs it too). The document is null if the user cancels.
    /// </summary>
    private async Task<(PdfDocument? Doc, string? Password)> LoadDocumentAsync(StorageFile file)
    {
        string? password = null;
        while (true)
        {
            try
            {
                var doc = password is null
                    ? await PdfDocument.LoadFromFileAsync(file)
                    : await PdfDocument.LoadFromFileAsync(file, password);
                return (doc, password);
            }
            catch (Exception ex) when (ex.HResult == WrongPasswordHResult)
            {
                password = await AskPasswordAsync(retry: password is not null);
                if (password is null) return (null, null);
            }
        }
    }

    private async Task<string?> AskPasswordAsync(bool retry)
    {
        await WaitUntilLoadedAsync();
        var box = new PasswordBox { PlaceholderText = Loc.Get("pw.placeholder") };
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = Loc.Get(retry ? "pw.retryTitle" : "pw.title"),
            Content = box,
            PrimaryButtonText = Loc.Get("pw.open"),
            CloseButtonText = Loc.Get("pw.cancel"),
            DefaultButton = ContentDialogButton.Primary,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? box.Password : null;
    }

    /// <summary>On fast launches the page can start loading before it is attached to the window (no XamlRoot yet).</summary>
    private async Task WaitUntilLoadedAsync()
    {
        if (XamlRoot is not null) return;
        var tcs = new TaskCompletionSource();
        void OnLoaded(object s, RoutedEventArgs e) { Loaded -= OnLoaded; tcs.TrySetResult(); }
        Loaded += OnLoaded;
        if (XamlRoot is not null) { Loaded -= OnLoaded; return; }
        await tcs.Task;
    }

    // ---------------------------------------------------------------- layout

    /// <summary>Displayed sizes for a rotation: a quarter turn swaps width and height.</summary>
    private void SetRotationSizes(int rotation)
    {
        _rotation = rotation;
        var swap = rotation % 180 != 0;
        _sizes = _baseSizes.Select(s => swap ? new Size(s.Height, s.Width) : s).ToArray();
        _layoutSizes = _sizes.Select(s => (s.Width, s.Height)).ToArray();
    }

    /// <summary>
    /// Only pages near the viewport own a frame; frames are recycled, so the element count stays small.
    /// A frame is the page as displayed; inside it the page content (bitmap and highlight layer) keeps the page's
    /// own orientation and is turned by a transform, so rotating never re-renders and highlights stay aligned.
    /// </summary>
    private Border GetFrame(int i)
    {
        if (_frames[i] is { } existing) return existing;
        if (!_framePool.TryPop(out var frame))
        {
            _pageShadow ??= new ThemeShadow();
            var content = new Grid
            {
                RenderTransformOrigin = new Point(0.5, 0.5),
                RenderTransform = new RotateTransform(),
                Children =
                {
                    new Image { Stretch = Stretch.Fill },
                    new Viewbox
                    {
                        Stretch = Stretch.Fill,
                        Child = new Canvas { Width = HighlightSpace, Height = HighlightSpace },
                    },
                },
            };
            frame = new Border
            {
                Child = new Canvas { IsHitTestVisible = false, Children = { content } },
                Shadow = _pageShadow,
                Translation = new System.Numerics.Vector3(0, 0, 12),
                Visibility = Visibility.Collapsed,
            };
            Pages.Children.Add(frame);
        }
        frame.Background = PaperBrush();
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(frame, Loc.Format("viewer.page", i + 1));
        _frames[i] = frame;
        DrawHighlights(i);
        return frame;
    }

    private Brush PaperBrush() => new SolidColorBrush(_night ? Windows.UI.Color.FromArgb(255, 25, 25, 25) : Microsoft.UI.Colors.White);

    private static Grid FrameContent(Border frame) => (Grid)((Canvas)frame.Child).Children[0];

    private static Image FrameImage(Border frame) => (Image)FrameContent(frame).Children[0];

    private static Canvas FrameHighlights(Border frame) => (Canvas)((Viewbox)FrameContent(frame).Children[1]).Child;

    private double PageLeft(int page) => _layout?.Lefts[page] ?? PagePadding;

    private void ReleaseFrame(int i)
    {
        if (i < 0 || i >= _frames.Length || _frames[i] is not { } frame) return;
        _frames[i] = null;
        _generation[i]++; // drops a render still in flight for this page
        _renderedWidth[i] = 0;
        _rendered.Remove(i);
        FrameImage(frame).Source = null;
        FrameHighlights(frame).Children.Clear();
        frame.Visibility = Visibility.Collapsed;
        _framePool.Push(frame);
    }

    private void LayoutPages()
    {
        if (_doc is null) return;
        _layout = PageLayout.Build(_layoutSizes, _zoom, _mode, Scroller.ViewportWidth, Math.Max(100, Scroller.ViewportHeight),
            PagePadding, PageGap);
        _tops = _layout.Tops;
        _total = _layout.Total;
        Pages.Height = Math.Min(_total, ScrollWindow.Extent);
        Pages.Width = _layout.Width;

        // The built-in scroll bar only knows the window, so long documents get one that spans the whole document.
        var windowed = _total > ScrollWindow.Extent;
        Scroller.VerticalScrollBarVisibility = windowed || _mode == ViewMode.SinglePage
            ? ScrollBarVisibility.Hidden
            : ScrollBarVisibility.Auto;
        DocumentBar.Visibility = windowed && _mode != ViewMode.SinglePage ? Visibility.Visible : Visibility.Collapsed;
        UpdateZoomBox();
    }

    /// <summary>Single page mode turns pages with the wheel and keys, so the scroller must not scroll by itself.</summary>
    private void ApplyScrollMode() =>
        Scroller.VerticalScrollMode = _mode == ViewMode.SinglePage ? ScrollMode.Disabled : ScrollMode.Enabled;

    /// <summary>Places the pages in [from, to] at their on-screen positions and hides the rest.</summary>
    private void PositionPages(int from, int to)
    {
        for (var i = _shownFrom; i <= _shownTo; i++)
            if (i < from || i > to) ReleaseFrame(i);

        for (var i = from; i <= to; i++)
        {
            var frame = GetFrame(i);
            var width = _sizes[i].Width * _zoom;
            var height = _sizes[i].Height * _zoom;
            frame.Width = width;
            frame.Height = height;

            var content = FrameContent(frame);
            var baseWidth = _baseSizes[i].Width * _zoom;
            var baseHeight = _baseSizes[i].Height * _zoom;
            content.Width = baseWidth;
            content.Height = baseHeight;
            Canvas.SetLeft(content, (width - baseWidth) / 2);
            Canvas.SetTop(content, (height - baseHeight) / 2);
            ((RotateTransform)content.RenderTransform).Angle = _rotation;

            Canvas.SetTop(frame, _tops[i] - _windowStart);
            Canvas.SetLeft(frame, PageLeft(i));
            frame.Visibility = Visibility.Visible;
        }
        _shownFrom = from;
        _shownTo = to;
    }

    /// <summary>The page at a document offset (the first page of its row when two pages are side by side).</summary>
    private int PageAt(double y) => _layout?.PageAt(y) ?? 0;

    private int PagesPerRow => PageLayout.PagesPerRow(_mode);

    private int RowStart(int page) => PageLayout.RowStart(page, _mode);

    /// <summary>Document offset to scroll to for a page: the gap above it, or the start of its screen in single page mode.</summary>
    private double PageStart(int page)
    {
        page = RowStart(Math.Clamp(page, 0, PageCount - 1));
        return _tops[page] - (_mode == ViewMode.SinglePage ? PagePadding : PageGap);
    }

    private double RowHeight(int page)
    {
        var start = RowStart(page);
        double height = 0;
        for (var i = start; i < Math.Min(PageCount, start + PagesPerRow); i++) height = Math.Max(height, PageHeight(i));
        return height;
    }

    private void SetZoom(double zoom)
    {
        if (_doc is null) return;
        zoom = Math.Clamp(zoom, MinZoom, MaxZoom);

        // Keep the page under the top of the viewport (and the position inside it) stable.
        var page = PageAt(RealOffset);
        var fraction = (RealOffset - _tops[page]) / Math.Max(1, PageHeight(page));

        _zoom = zoom;
        LayoutPages();
        Pages.UpdateLayout();
        ScrollToOffset(_mode == ViewMode.SinglePage && fraction <= 0 ? PageStart(page) : _tops[page] + fraction * PageHeight(page));
        RestartSaveTimer();
    }

    private double PageHeight(int page) => _sizes[page].Height * _zoom;

    private void StepZoom(double factor)
    {
        _fitWidth = false;
        _fitPage = false;
        SetZoom(_zoom * factor);
    }

    private void SetFixedZoom(double zoom)
    {
        _fitWidth = false;
        _fitPage = false;
        SetZoom(zoom);
    }

    private double ViewportWidth => Math.Max(100, Scroller.ActualWidth - 2 * PagePadding - 20);

    private double FitWidthZoom() => ViewportWidth / PageLayout.MaxRowWidth(_layoutSizes, _mode, PageGap);

    private double FitPageZoom(int page)
    {
        var (width, height) = PageLayout.RowSize(_layoutSizes, _mode, page, PageGap);
        var availableHeight = Math.Max(100, Scroller.ActualHeight - 2 * PagePadding);
        return Math.Min(ViewportWidth / Math.Max(1, width), availableHeight / Math.Max(1, height));
    }

    private void ApplyFitWidth()
    {
        _fitWidth = true;
        _fitPage = false;
        SetZoom(FitWidthZoom());
    }

    private void ApplyFitPage()
    {
        if (_doc is null) return;
        _fitWidth = false;
        _fitPage = true;
        var page = _currentPage;
        SetZoom(FitPageZoom(page));
        ScrollToPage(page);
    }

    private void ScrollToPage(int page)
    {
        if (_doc is null) return;
        Pages.UpdateLayout();
        ScrollToOffset(PageStart(page));
    }

    /// <summary>Scrolls to a document offset, sliding the scrollable window first when it needs to move.</summary>
    private void ScrollToOffset(double offset, double? horizontal = null)
    {
        offset = Math.Clamp(offset, 0, Math.Max(0, _total - Scroller.ViewportHeight));
        var start = ScrollWindow.Place(_windowStart, offset, _total);
        var slid = start != _windowStart;
        _windowStart = start;

        // ChangeView lands on a later tick; until then VerticalOffset is stale, so remember where we are going.
        _pendingOffset = offset;
        _pendingSince = Environment.TickCount64;
        Scroller.ChangeView(horizontal, offset - start, null, true);
        if (HasArrived(offset)) _pendingOffset = null;

        // After a slide the pages must move in the same tick as the view (OnViewChanged), or a blank frame shows.
        if (!slid || _pendingOffset is null) UpdateVisible();
    }

    private bool HasArrived(double offset) => Math.Abs(Scroller.VerticalOffset - (offset - _windowStart)) < 1;

    private void SyncDocumentBar(double top)
    {
        if (DocumentBar.Visibility != Visibility.Visible) return;
        var viewport = Scroller.ViewportHeight;
        _updatingBar = true;
        DocumentBar.ViewportSize = viewport;
        DocumentBar.LargeChange = viewport * 0.9;
        DocumentBar.Maximum = Math.Max(0, _total - viewport);
        DocumentBar.Value = top;
        _updatingBar = false;
    }

    // ---------------------------------------------------------------- rendering

    private void UpdateVisible()
    {
        if (_doc is null || _suspended || _layout is null) return;

        var top = RealOffset;
        var first = PageAt(top);
        var last = Math.Min(PageCount - 1, PageAt(top + Scroller.ViewportHeight) + PagesPerRow - 1);
        var around = KeepAround * PagesPerRow;
        PositionPages(Math.Max(0, first - around), Math.Min(PageCount - 1, last + around));

        // Zoomed in, a single page is huge: render only what is on screen and keep fewer pages around.
        var ahead = _zoom > 2 ? 0 : PagesPerRow;
        var keep = _zoom > 2 ? PagesPerRow : around;
        for (var i = Math.Max(0, first - ahead); i <= Math.Min(PageCount - 1, last + ahead); i++)
        {
            var target = TargetPixelWidth(i);
            if (_renderedWidth[i] != target) _ = RenderPageAsync(i, target);
        }

        _evict.Clear();
        foreach (var i in _rendered)
            if (i < first - keep || i > last + keep) _evict.Add(i);
        foreach (var i in _evict)
        {
            _generation[i]++;
            _renderedWidth[i] = 0;
            _rendered.Remove(i);
            if (_frames[i] is { } frame) FrameImage(frame).Source = null;
        }

        var current = PageAt(top + Scroller.ViewportHeight / 3);
        if (current != _currentPage) SetCurrentPage(current);
        SyncDocumentBar(top);
    }

    /// <summary>Bitmap width for a page, in pixels of the page's own (unrotated) orientation.</summary>
    private int TargetPixelWidth(int page)
    {
        var scale = XamlRoot?.RasterizationScale ?? 1;
        var size = _baseSizes[page];
        var aspect = size.Height / size.Width;
        var width = Math.Ceiling(size.Width * _zoom * scale);
        width = Math.Min(width, Math.Min(MaxBitmapWidth, Math.Min(MaxBitmapHeight / aspect, Math.Sqrt(MaxBitmapPixels / aspect))));
        return (int)Math.Max(1, Math.Floor(width));
    }

    private async Task RenderPageAsync(int index, int pixelWidth)
    {
        var doc = _doc;
        if (doc is null) return;

        var generation = ++_generation[index];
        _renderedWidth[index] = pixelWidth;
        _rendered.Add(index);
        var night = _night;
        var entered = false;
        try
        {
            await _renderGate.WaitAsync();
            entered = true;
            if (generation != _generation[index] || doc != _doc) return; // superseded while queued

            var size = _baseSizes[index];
            var pixelHeight = (uint)Math.Max(1, Math.Round(pixelWidth * size.Height / size.Width));

            using var stream = new InMemoryRandomAccessStream();
            using (var page = doc.GetPage((uint)index))
            {
                await page.RenderToStreamAsync(stream, new PdfPageRenderOptions
                {
                    DestinationWidth = (uint)pixelWidth,
                    DestinationHeight = pixelHeight,
                });
            }

            if (generation != _generation[index] || doc != _doc) return;

            var bitmap = await PdfRenderService.ToImageAsync(stream, night);
            if (generation != _generation[index] || doc != _doc || night != _night) return;

            if (_frames[index] is { } frame) FrameImage(frame).Source = bitmap;
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Failed to render page {Page}", index + 1);
            if (generation == _generation[index]) { _renderedWidth[index] = 0; _rendered.Remove(index); }
        }
        finally
        {
            if (entered) _renderGate.Release();
        }
    }

    /// <summary>Drops every page bitmap so the visible ones render again (after night mode changes).</summary>
    private void RerenderAll()
    {
        foreach (var i in _rendered.ToList())
        {
            _generation[i]++;
            _renderedWidth[i] = 0;
        }
        _rendered.Clear();
        for (var i = _shownFrom; i <= _shownTo; i++)
            if (_frames[i] is { } frame) frame.Background = PaperBrush();
        UpdateVisible();
    }

    // ---------------------------------------------------------------- current page

    private void SetCurrentPage(int page)
    {
        _currentPage = page;
        _updatingBox = true;
        PageBox.Value = page + 1;
        _updatingBox = false;
        var count = Math.Max(1, PageCount);
        var last = Math.Min(count, RowStart(page) + PagesPerRow);
        StatusPageText.Text = Loc.Format("doc.pageOf", page + 1, count);
        ReadProgress.Value = last * 100.0 / count;
        PreviousButton.IsEnabled = page > 0;
        NextButton.IsEnabled = RowStart(page) + PagesPerRow < count;
        SyncPageList();
        UpdateBookmarkToggle();
        RestartSaveTimer();
    }

    private void RestartSaveTimer()
    {
        if (_closed) return;
        _saveTimer.Stop();
        _saveTimer.Start();
    }

    /// <summary>Records the page and view in the library and lets the tab session save the full position.</summary>
    private void SaveProgress()
    {
        if (_doc is null || _closed) return;
        if (CaptureState() is { } state) _ = _recent.SaveViewAsync(_path, state, (int)_doc.PageCount);
        StateChanged?.Invoke(this, EventArgs.Empty);
    }

    private void GoToRow(int step)
    {
        if (_doc is null) return;
        var target = Math.Clamp(RowStart(_currentPage) + step * PagesPerRow, 0, PageCount - 1);
        if (_fitPage)
        {
            // Pages of different sizes each fit the window in turn.
            _zoom = Math.Clamp(FitPageZoom(target), MinZoom, MaxZoom);
            LayoutPages();
        }
        ScrollToPage(target);
    }

    // ---------------------------------------------------------------- events

    private void OnViewChanged(object? sender, ScrollViewerViewChangedEventArgs e)
    {
        if (_suspended) return;
        if (_pendingOffset is { } pending)
        {
            // The time limit covers a target the scroller clamped and so will never reach.
            if (!HasArrived(pending) && Environment.TickCount64 - _pendingSince < PendingTimeoutMs) return;
            _pendingOffset = null;
        }

        // Slide only once scrolling settles: moving the view would cut off a running pan or wheel animation.
        if (!e.IsIntermediate && _doc is not null && ScrollWindow.Place(_windowStart, RealOffset, _total) != _windowStart)
            ScrollToOffset(RealOffset);
        else
            UpdateVisible();
    }

    private void OnDocumentBarChanged(object sender, Microsoft.UI.Xaml.Controls.Primitives.RangeBaseValueChangedEventArgs e)
    {
        if (!_updatingBar && _doc is not null) ScrollToOffset(e.NewValue);
    }

    private void OnScrollerSizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (_doc is null || _suspended) return;
        if (_fitWidth) SetZoom(FitWidthZoom());
        else if (_fitPage) SetZoom(FitPageZoom(_currentPage));
        else
        {
            var state = CaptureState();
            LayoutPages();
            if (state is not null && _mode == ViewMode.SinglePage) ScrollToPage(state.Page);
            else UpdateVisible();
        }
    }

    private void OnPageBoxChanged(NumberBox sender, NumberBoxValueChangedEventArgs args)
    {
        if (_updatingBox || _doc is null) return;
        if (double.IsNaN(args.NewValue))
        {
            _updatingBox = true;
            sender.Value = _currentPage + 1;
            _updatingBox = false;
            return;
        }
        ScrollToPage((int)args.NewValue - 1);
        Scroller.Focus(FocusState.Programmatic);
    }

    /// <summary>
    /// Ctrl+wheel zooms around the pointer: the document point under it stays under it. In single page mode the
    /// wheel scrolls through a page taller than the window and then turns to the next or previous one.
    /// </summary>
    private void OnPagesWheel(object sender, PointerRoutedEventArgs e)
    {
        if (_doc is null) return;
        var point = e.GetCurrentPoint(Scroller);
        var delta = point.Properties.MouseWheelDelta;

        if (e.KeyModifiers.HasFlag(VirtualKeyModifiers.Control))
        {
            ZoomAround(point.Position, delta > 0 ? 1.1 : 1 / 1.1);
            e.Handled = true;
            return;
        }

        if (_mode != ViewMode.SinglePage || point.Properties.IsHorizontalMouseWheel) return;
        TurnOrScroll(delta < 0 ? 1 : -1, WheelStep);
        e.Handled = true;
    }

    /// <summary>Single page mode: scrolls inside the current page while there is more of it, then turns the page.</summary>
    private void TurnOrScroll(int direction, double step)
    {
        var row = RowStart(_currentPage);
        var top = RealOffset;
        var viewport = Scroller.ViewportHeight;
        var pageTop = _tops[row] - PagePadding;
        var pageBottom = _tops[row] + RowHeight(row) + PagePadding;

        if (direction > 0 && top + viewport < pageBottom - 1) ScrollToOffset(Math.Min(top + step, pageBottom - viewport));
        else if (direction < 0 && top > pageTop + 1) ScrollToOffset(Math.Max(top - step, pageTop));
        else GoToRow(direction);
    }

    private void ZoomAround(Point pointer, double factor)
    {
        // The document point under the pointer, relative to its page, before zooming.
        var docY = RealOffset + pointer.Y;
        var page = PageAt(docY);
        var fy = (docY - _tops[page]) / Math.Max(1, PageHeight(page));
        var docX = Scroller.HorizontalOffset + pointer.X;
        var fx = (docX - PageLeft(page)) / Math.Max(1, _sizes[page].Width * _zoom);

        _fitWidth = false;
        _fitPage = false;
        _zoom = Math.Clamp(_zoom * factor, MinZoom, MaxZoom);
        LayoutPages();
        Pages.UpdateLayout();

        var newY = _tops[page] + fy * PageHeight(page) - pointer.Y;
        var newX = PageLeft(page) + fx * _sizes[page].Width * _zoom - pointer.X;
        ScrollToOffset(newY, Math.Max(0, newX));
        RestartSaveTimer();
    }

    private void OnKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (_doc is null || e.OriginalSource is TextBox or PasswordBox or NumberBox or ComboBox) return;
        if (Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control)
                .HasFlag(Windows.UI.Core.CoreVirtualKeyStates.Down)) return;

        var screen = Scroller.ViewportHeight * 0.9;
        var single = _mode == ViewMode.SinglePage;
        switch (e.Key)
        {
            case VirtualKey.Home: ScrollToPage(0); break;
            case VirtualKey.End: ScrollToPage(PageCount - 1); break;
            case VirtualKey.PageDown or VirtualKey.Space when single: GoToRow(1); break;
            case VirtualKey.PageUp when single: GoToRow(-1); break;
            case VirtualKey.Down when single: TurnOrScroll(1, 60); break;
            case VirtualKey.Up when single: TurnOrScroll(-1, 60); break;
            case VirtualKey.PageDown or VirtualKey.Space: ScrollBy(screen); break;
            case VirtualKey.PageUp: ScrollBy(-screen); break;
            case VirtualKey.Down: ScrollBy(60); break;
            case VirtualKey.Up: ScrollBy(-60); break;
            case VirtualKey.Right: Scroller.ChangeView(Scroller.HorizontalOffset + 60, null, null, true); break;
            case VirtualKey.Left: Scroller.ChangeView(Scroller.HorizontalOffset - 60, null, null, true); break;
            default: return;
        }
        e.Handled = true;
    }

    private void ScrollBy(double delta) => ScrollToOffset(RealOffset + delta);

    private void OnLanguageChanged(object? sender, EventArgs e)
    {
        if (_errorKey is not null) ErrorBar.Message = Loc.Get(_errorKey);
        for (var i = 0; i < _frames.Length; i++)
            if (_frames[i] is { } frame)
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(frame, Loc.Format("viewer.page", i + 1));
        if (_doc is not null) SetCurrentPage(_currentPage);
        FillZoomBox();
        UpdateZoomBox();
        UpdateFindCount();
        RefreshNotes();
    }

    private void OnPreviousPage(object sender, RoutedEventArgs e) => GoToRow(-1);
    private void OnNextPage(object sender, RoutedEventArgs e) => GoToRow(1);
    private void OnZoomIn(object sender, RoutedEventArgs e) => StepZoom(1.2);
    private void OnZoomOut(object sender, RoutedEventArgs e) => StepZoom(1 / 1.2);
    private void OnFitWidth(object sender, RoutedEventArgs e) => ApplyFitWidth();

    // ---------------------------------------------------------------- zoom box

    private static readonly double[] ZoomPresets = [0.5, 0.75, 1, 1.25, 1.5, 2, 4];
    private bool _updatingZoomBox;

    private void FillZoomBox()
    {
        _updatingZoomBox = true;
        ZoomBox.Items.Clear();
        foreach (var preset in ZoomPresets) ZoomBox.Items.Add($"{preset * 100:0}%");
        ZoomBox.Items.Add(Loc.Get("viewer.fitWidth.name"));
        ZoomBox.Items.Add(Loc.Get("viewer.fitPage"));
        _updatingZoomBox = false;
    }

    /// <summary>The box always shows the zoom as a percentage, whichever way it was chosen.</summary>
    private void UpdateZoomBox()
    {
        if (ZoomBox.Items.Count == 0) FillZoomBox();
        _updatingZoomBox = true;
        ZoomBox.SelectedIndex = -1;
        ZoomBox.Text = $"{_zoom * 100:0}%";
        _updatingZoomBox = false;
    }

    private void OnZoomBoxSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_updatingZoomBox || _doc is null || ZoomBox.SelectedIndex < 0) return;
        var index = ZoomBox.SelectedIndex;
        // Applying changes the box's own selection, which it does not allow while this event is raised.
        DispatcherQueue.TryEnqueue(() =>
        {
            if (index < ZoomPresets.Length) SetFixedZoom(ZoomPresets[index]);
            else if (index == ZoomPresets.Length) ApplyFitWidth();
            else ApplyFitPage();
            UpdateZoomBox();
            Scroller.Focus(FocusState.Programmatic);
        });
    }

    private void OnZoomBoxTextSubmitted(ComboBox sender, ComboBoxTextSubmittedEventArgs args)
    {
        args.Handled = true;
        var text = args.Text.Replace("%", string.Empty).Trim();
        if (double.TryParse(text, System.Globalization.NumberStyles.Float, Loc.Service.Culture, out var percent)
            || double.TryParse(text, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out percent))
            SetFixedZoom(percent / 100);
        DispatcherQueue.TryEnqueue(UpdateZoomBox);
    }

    /// <summary>On narrow windows the zoom buttons go first, then page stepping; the page box and zoom box stay.</summary>
    private void OnToolbarSizeChanged(object sender, SizeChangedEventArgs e)
    {
        var width = e.NewSize.Width;
        var zoomButtons = width < 820 ? Visibility.Collapsed : Visibility.Visible;
        ZoomOutButton.Visibility = zoomButtons;
        ZoomInButton.Visibility = zoomButtons;
        FitWidthButton.Visibility = zoomButtons;
        var stepping = width < 600 ? Visibility.Collapsed : Visibility.Visible;
        PreviousButton.Visibility = stepping;
        NextButton.Visibility = stepping;
        PageCountText.Visibility = stepping;
        TitleText.Visibility = width < 520 ? Visibility.Collapsed : Visibility.Visible;
    }
}
