using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using PdfReader.Core;
using PdfReader.Localization;
using PdfReader.Services;
using Windows.ApplicationModel.DataTransfer;
using Windows.Foundation;
using Windows.System;

namespace PdfReader.Views;

/// <summary>
/// Text selection: drag with the mouse or pen to select (Shift+click extends, double-click picks a word),
/// Ctrl+C or the context menu copies, Ctrl+A selects everything. Touch keeps panning the document.
/// </summary>
public sealed partial class ViewerPage
{
    // Highlights are drawn on a canvas of this size that a Viewbox stretches over the page, so zooming never redraws.
    private const double HighlightSpace = 1000;
    private const double AutoScrollStep = 0.25; // share of the distance past the edge scrolled per tick

    private DocumentText? _text;
    private TextPosition _anchor;
    private TextPosition _focus;
    private bool _hasSelection;
    private bool _selecting;
    private Point _dragPoint; // pointer position relative to the scroller while dragging
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _autoScroll;
    private Brush? _highlightBrush; // selection
    private Brush? _markerBrush; // saved highlights
    private Brush? _matchBrush; // search matches
    private Brush? _currentMatchBrush;
    private PageLink? _pressedLink; // the link under a mouse press; followed on release unless text was dragged
    private Point _pressPoint;
    private string? _hoverUri;

    private bool HasSelection => _hasSelection && _anchor != _focus;
    private TextPosition SelectionStart => _anchor < _focus ? _anchor : _focus;
    private TextPosition SelectionEnd => _anchor < _focus ? _focus : _anchor;

    private void InitializeSelection()
    {
        Pages.PointerPressed += OnPagesPressed;
        Pages.PointerMoved += OnPagesMoved;
        Pages.PointerReleased += OnPagesReleased;
        Pages.PointerCaptureLost += (_, _) => EndDrag();
        Pages.PointerExited += (_, _) => { if (!_selecting) ProtectedCursor = null; };
        Pages.DoubleTapped += OnPagesDoubleTapped;
        Pages.RightTapped += OnPagesRightTapped;
        Pages.Tapped += OnPagesTapped;

        AddTextAccelerator(VirtualKey.C, () => _ = CopySelectionAsync());
        AddTextAccelerator(VirtualKey.A, SelectAll);

        _autoScroll = DispatcherQueue.CreateTimer();
        _autoScroll.Interval = TimeSpan.FromMilliseconds(30);
        _autoScroll.Tick += (_, _) => OnAutoScroll();
    }

    /// <summary>Like the other shortcuts, but leaves Ctrl+C/Ctrl+A to a focused text box.</summary>
    private void AddTextAccelerator(VirtualKey key, Action action)
    {
        var accelerator = new KeyboardAccelerator { Key = key, Modifiers = VirtualKeyModifiers.Control };
        accelerator.Invoked += (_, e) =>
        {
            if (_doc is null || FocusManager.GetFocusedElement(XamlRoot) is TextBox or PasswordBox) return;
            action();
            e.Handled = true;
        };
        KeyboardAccelerators.Add(accelerator);
    }

    private void OpenTextLayer(string? password)
    {
        _text?.Dispose();
        _text = new DocumentText(_path, password, _logger);
        _hasSelection = false;
    }

    private void CloseTextLayer()
    {
        _autoScroll?.Stop();
        _text?.Dispose();
        _text = null;
        _hasSelection = false;
    }

    // ---------------------------------------------------------------- hit testing

    /// <summary>
    /// The page under a point relative to the scroller, and the point in that page's own fractions (0..1 across and
    /// down the page as stored in the file, whatever the rotation), which is what the text layer uses.
    /// </summary>
    private (int Page, double X, double Y) HitPage(Point scrollerPoint)
    {
        var docY = RealOffset + scrollerPoint.Y;
        var x = Scroller.HorizontalOffset + scrollerPoint.X;
        var page = PageAt(docY);

        // In the gap below a row, the next row is closer when the point is past the middle of the gap.
        var next = RowStart(page) + PagesPerRow;
        if (next < _tops.Length && docY > _tops[page] + RowHeight(page) + PageGap / 2) page = next;

        // Side by side, the right page starts halfway through the gap between the two.
        if (_mode == ViewMode.TwoPages && page + 1 < _tops.Length && RowStart(page + 1) == page
            && x >= PageLeft(page + 1) - PageGap * _zoom / 2)
            page++;

        var dx = (x - PageLeft(page)) / (_sizes[page].Width * _zoom);
        var dy = (docY - _tops[page]) / PageHeight(page);
        var (u, v) = ToPageSpace(dx, dy);
        return (page, u, v);
    }

    /// <summary>Displayed fractions to the page's own fractions, undoing the clockwise rotation.</summary>
    private (double U, double V) ToPageSpace(double x, double y) => _rotation switch
    {
        90 => (y, 1 - x),
        180 => (1 - x, 1 - y),
        270 => (1 - y, x),
        _ => (x, y),
    };

    /// <summary>How far down the displayed page a point of the page's own space is.</summary>
    private double DisplayedY(double u, double v) => _rotation switch
    {
        90 => u,
        180 => 1 - v,
        270 => 1 - u,
        _ => v,
    };

    /// <summary>The caret under a point; loads the page's text when it is not cached yet.</summary>
    private async Task<TextPosition?> CaretAtAsync(Point scrollerPoint)
    {
        if (_text is not { } text) return null;
        var (page, x, y) = HitPage(scrollerPoint);
        var pageText = text.TryGet(page) ?? await text.GetAsync(page);
        if (text != _text) return null; // the document changed meanwhile
        return new TextPosition(page, pageText.CaretAt(x, y));
    }

    // ---------------------------------------------------------------- pointer

    private static bool IsTextPointer(PointerRoutedEventArgs e) =>
        e.Pointer.PointerDeviceType != PointerDeviceType.Touch;

    private async void OnPagesPressed(object sender, PointerRoutedEventArgs e)
    {
        if (_doc is null || !IsTextPointer(e)) return;
        var point = e.GetCurrentPoint(Scroller);
        if (!point.Properties.IsLeftButtonPressed) return;

        Scroller.Focus(FocusState.Pointer);
        Pages.CapturePointer(e.Pointer);
        e.Handled = true;

        var extend = e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift) && _hasSelection;
        _selecting = true;
        _dragPoint = point.Position;
        _pressPoint = point.Position;
        _pressedLink = extend ? null : LinkAt(point.Position);

        if (await CaretAtAsync(point.Position) is not { } caret) return;
        if (!extend) _anchor = caret;
        _focus = caret;
        _hasSelection = true;
        RedrawSelection();
    }

    private async void OnPagesMoved(object sender, PointerRoutedEventArgs e)
    {
        if (_doc is null || _text is null || !IsTextPointer(e)) return;
        var position = e.GetCurrentPoint(Scroller).Position;

        if (!_selecting)
        {
            UpdateCursor(position);
            return;
        }

        _dragPoint = position;
        var outside = position.Y < 0 || position.Y > Scroller.ViewportHeight;
        if (outside) _autoScroll?.Start();
        else _autoScroll?.Stop();

        await ExtendToAsync(position);
    }

    private void OnPagesReleased(object sender, PointerRoutedEventArgs e)
    {
        if (!_selecting) return;
        Pages.ReleasePointerCapture(e.Pointer);
        EndDrag();

        // A click (not a drag) on a link follows it.
        if (_pressedLink is not { } link) return;
        _pressedLink = null;
        var at = e.GetCurrentPoint(Scroller).Position;
        if (Math.Abs(at.X - _pressPoint.X) > 4 || Math.Abs(at.Y - _pressPoint.Y) > 4) return;
        _hasSelection = false;
        RedrawSelection();
        FollowLink(link);
    }

    /// <summary>Touch keeps panning, so a tap is how a finger follows a link.</summary>
    private void OnPagesTapped(object sender, TappedRoutedEventArgs e)
    {
        if (e.PointerDeviceType != PointerDeviceType.Touch || LinkAt(e.GetPosition(Scroller)) is not { } link) return;
        FollowLink(link);
        e.Handled = true;
    }

    /// <summary>The link under a point, when the page's text layer is already loaded.</summary>
    private PageLink? LinkAt(Point scrollerPoint)
    {
        if (_text is null || _tops.Length == 0) return null;
        var (page, x, y) = HitPage(scrollerPoint);
        return _text.TryGet(page)?.LinkAt(x, y);
    }

    private void FollowLink(PageLink link)
    {
        if (link.Uri is { } address)
        {
            _ = OpenUriAsync(address);
            return;
        }
        if (link.TargetPage is not { } page || page < 0 || page >= _tops.Length) return;

        // The destination's top is in PDF points from the bottom of the page; page sizes are in DIPs (96 per inch).
        GoToDestination(page, link.TargetTop);
    }

    /// <summary>Scrolls to a page, at a destination top (PDF points from the bottom of the page) when one is known.</summary>
    private void GoToDestination(int page, double? top)
    {
        page = Math.Clamp(page, 0, _tops.Length - 1);
        var offset = PageStart(page);
        if (top is { } t && _baseSizes[page].Height > 0 && _mode != ViewMode.SinglePage)
        {
            var v = Math.Clamp(1 - t * 96 / 72 / _baseSizes[page].Height, 0, 1);
            offset = _tops[page] + DisplayedY(0.5, v) * PageHeight(page) - PageGap;
        }
        Pages.UpdateLayout();
        ScrollToOffset(offset);
    }

    private async Task OpenUriAsync(string address)
    {
        try
        {
            await Launcher.LaunchUriAsync(new Uri(address));
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Failed to open the link {Uri}", address);
        }
    }

    private void EndDrag()
    {
        _selecting = false;
        _autoScroll?.Stop();
    }

    private void OnAutoScroll()
    {
        if (!_selecting) { _autoScroll?.Stop(); return; }
        var past = _dragPoint.Y < 0 ? _dragPoint.Y : _dragPoint.Y - Scroller.ViewportHeight;
        if (past == 0) return;
        ScrollBy(Math.Clamp(past * AutoScrollStep, -200, 200) + Math.Sign(past) * 4);
        _ = ExtendToAsync(_dragPoint);
    }

    private async Task ExtendToAsync(Point scrollerPoint)
    {
        if (await CaretAtAsync(scrollerPoint) is not { } caret || !_selecting || caret == _focus) return;
        _focus = caret;
        RedrawSelection();
    }

    private void UpdateCursor(Point scrollerPoint)
    {
        var (page, x, y) = HitPage(scrollerPoint);
        if (_text!.TryGet(page) is not { } pageText)
        {
            _ = _text.GetAsync(page); // warm the cache so a press right after has the text
            return;
        }
        var onPage = x is >= 0 and <= 1;
        var link = onPage ? pageText.LinkAt(x, y) : null;
        ProtectedCursor = link is not null ? InputSystemCursor.Create(InputSystemCursorShape.Hand)
            : onPage && pageText.IsOverText(x, y) ? InputSystemCursor.Create(InputSystemCursorShape.IBeam)
            : null;
        if (link?.Uri != _hoverUri)
        {
            _hoverUri = link?.Uri;
            ToolTipService.SetToolTip(Pages, _hoverUri); // shows where a web link goes before it is clicked
        }
    }

    private async void OnPagesDoubleTapped(object sender, DoubleTappedRoutedEventArgs e)
    {
        if (_text is not { } text || e.PointerDeviceType == PointerDeviceType.Touch) return;
        var (page, x, y) = HitPage(e.GetPosition(Scroller));
        var pageText = await text.GetAsync(page);
        var (start, end) = pageText.WordAt(x, y);
        if (start == end || text != _text) return;

        EndDrag();
        _anchor = new TextPosition(page, start);
        _focus = new TextPosition(page, end);
        _hasSelection = true;
        RedrawSelection();
        e.Handled = true;
    }

    private void OnPagesRightTapped(object sender, RightTappedRoutedEventArgs e)
    {
        if (_doc is null) return;
        var copy = new MenuFlyoutItem
        {
            Text = Loc.Get("viewer.copy"),
            Icon = new FontIcon { Glyph = "" },
            IsEnabled = HasSelection,
            KeyboardAcceleratorTextOverride = "Ctrl+C",
        };
        copy.Click += (_, _) => _ = CopySelectionAsync();
        var selectAll = new MenuFlyoutItem
        {
            Text = Loc.Get("viewer.selectAll"),
            Icon = new FontIcon { Glyph = "" },
            KeyboardAcceleratorTextOverride = "Ctrl+A",
        };
        selectAll.Click += (_, _) => SelectAll();

        var removes = HighlightsInSelection().Count > 0; // Highlight toggles off highlights in the selection
        var highlight = new MenuFlyoutItem
        {
            Text = Loc.Get(removes ? "viewer.removeHighlight" : "viewer.highlight"),
            Icon = new FontIcon { Glyph = "\uE7E6" },
            IsEnabled = HasSelection,
            KeyboardAcceleratorTextOverride = "Ctrl+H",
        };
        highlight.Click += (_, _) => _ = HighlightSelectionAsync();

        var menu = new MenuFlyout { Items = { copy, selectAll, highlight } };
        if (!removes && HighlightAt(e.GetPosition(Scroller)) is { } existing)
        {
            var remove = new MenuFlyoutItem { Text = Loc.Get("viewer.removeHighlight"), Icon = new FontIcon { Glyph = "\uE74D" } };
            remove.Click += (_, _) => _ = RemoveHighlightAsync(existing);
            menu.Items.Add(remove);
        }
        menu.ShowAt(Pages, e.GetPosition(Pages));
        e.Handled = true;
    }

    // ---------------------------------------------------------------- selection

    private void SelectAll()
    {
        if (_doc is null) return;
        EndDrag();
        _anchor = new TextPosition(0, 0);
        _focus = new TextPosition(_frames.Length - 1, int.MaxValue); // PageText clamps carets to its length
        _hasSelection = true;
        RedrawSelection();
    }

    /// <summary>The glyph range of a page covered by the selection, or null when the page is outside it.</summary>
    private (int Start, int End)? SelectedRange(int page)
    {
        if (!HasSelection) return null;
        var (start, end) = (SelectionStart, SelectionEnd);
        if (page < start.Page || page > end.Page) return null;
        return (page == start.Page ? start.Caret : 0, page == end.Page ? end.Caret : int.MaxValue);
    }

    private void RedrawSelection()
    {
        for (var i = _shownFrom; i <= _shownTo; i++) DrawHighlights(i);
    }

    /// <summary>
    /// Draws a page's markup on its frame, bottom to top: saved highlights, search matches, the selection.
    /// A page whose text is still loading is drawn when it arrives.
    /// </summary>
    private void DrawHighlights(int page)
    {
        if (page < 0 || page >= _frames.Length || _frames[page] is not { } frame) return;
        var layer = FrameHighlights(frame);
        layer.Children.Clear();
        if (_text is not { } text) return;

        var selection = SelectedRange(page);
        var saved = _highlights.GetValueOrDefault(page);
        var matches = _matchesByPage.GetValueOrDefault(page);
        if (selection is null && saved is null && matches is null) return;

        if (text.TryGet(page) is not { } pageText)
        {
            _ = LoadAndDrawAsync(text, page);
            return;
        }

        var accent = (Windows.UI.Color)Application.Current.Resources["SystemAccentColor"];
        _highlightBrush ??= new SolidColorBrush(accent) { Opacity = 0.35 };
        _markerBrush ??= new SolidColorBrush(Windows.UI.Color.FromArgb(255, 255, 214, 10)) { Opacity = _night ? 0.35 : 0.45 };
        _matchBrush ??= new SolidColorBrush(Windows.UI.Color.FromArgb(255, 255, 170, 0)) { Opacity = 0.35 };
        _currentMatchBrush ??= new SolidColorBrush(Windows.UI.Color.FromArgb(255, 255, 120, 0)) { Opacity = 0.6 };

        if (saved is not null)
            foreach (var h in saved) AddBoxes(layer, pageText.Highlight(h.Start, h.End), _markerBrush);
        if (matches is not null)
            foreach (var index in matches)
            {
                var m = _matches[index];
                AddBoxes(layer, pageText.Highlight(m.Start, m.End), index == _currentMatch ? _currentMatchBrush : _matchBrush);
            }
        if (selection is { } range) AddBoxes(layer, pageText.Highlight(range.Start, range.End), _highlightBrush);
    }

    private static void AddBoxes(Canvas layer, IEnumerable<TextRect> boxes, Brush brush)
    {
        foreach (var box in boxes)
        {
            var rect = new Rectangle
            {
                Fill = brush,
                Width = (box.Right - box.Left) * HighlightSpace,
                Height = (box.Bottom - box.Top) * HighlightSpace,
            };
            Canvas.SetLeft(rect, box.Left * HighlightSpace);
            Canvas.SetTop(rect, box.Top * HighlightSpace);
            layer.Children.Add(rect);
        }
    }

    private async Task LoadAndDrawAsync(DocumentText text, int page)
    {
        await text.GetAsync(page);
        if (text == _text && page >= _shownFrom && page <= _shownTo) DrawHighlights(page);
    }

    private async Task CopySelectionAsync()
    {
        if (_text is not { } text || !HasSelection) return;
        var (start, end) = (SelectionStart, SelectionEnd);

        var many = end.Page - start.Page > 20;
        if (many) BusyRing.IsActive = true;
        try
        {
            var parts = new List<string>();
            for (var page = start.Page; page <= end.Page && text == _text; page++)
            {
                var range = SelectedRange(page) ?? (0, 0);
                var part = (await text.GetAsync(page)).GetText(range.Start, range.End);
                if (part.Length > 0) parts.Add(part);
            }
            if (text != _text || parts.Count == 0) return;

            var package = new DataPackage();
            package.SetText(string.Join(Environment.NewLine, parts).ReplaceLineEndings());
            Clipboard.SetContent(package);
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Failed to copy the selection");
        }
        finally
        {
            if (many) BusyRing.IsActive = false;
        }
    }
}
