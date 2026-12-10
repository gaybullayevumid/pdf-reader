using System.Globalization;
using CommunityToolkit.Mvvm.ComponentModel;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using PdfReader.Localization;
using PdfReader.Models;
using PdfReader.Services;
using Windows.Data.Pdf;
using Windows.Storage.Streams;

namespace PdfReader.Views;

/// <summary>One entry of the page list: a placeholder sized like the page, filled with a thumbnail while it is on screen.</summary>
public sealed partial class PageThumbnail(int index, double width, double height, Brush paper) : ObservableObject
{
    public int Index { get; } = index;
    public string Label { get; } = (index + 1).ToString(CultureInfo.CurrentCulture);
    public string AccessibleName => Loc.Format("viewer.page", Index + 1);
    public double Width { get; } = width;
    public double Height { get; } = height;

    [ObservableProperty]
    public partial ImageSource? Image { get; set; }

    [ObservableProperty]
    public partial bool IsCurrent { get; set; }

    [ObservableProperty]
    public partial Brush Paper { get; set; } = paper;

    /// <summary>Bumped when the item leaves the screen or is rendered again, so a late render is dropped.</summary>
    internal int Generation { get; set; }
}

/// <summary>
/// The side pane: page thumbnails that follow the current page, the document outline, and the reader's bookmarks
/// and highlights. Only thumbnails the list has realized hold a bitmap, so long documents stay cheap.
/// </summary>
public sealed partial class ViewerPage
{
    private const double ThumbnailWidth = 116;
    private const double ThumbnailMaxHeight = 150;

    private readonly ISettingsService _settings = App.Services.GetRequiredService<ISettingsService>();
    private readonly SemaphoreSlim _thumbnailGate = new(1);
    private List<PageThumbnail> _thumbnails = [];
    private PageThumbnail? _currentThumbnail;
    private bool _immersive;

    private bool IsSidePaneShown => SidePane.Visibility == Visibility.Visible;

    private void InitializeSidePane()
    {
        var tab = Math.Clamp(_settings.SidePaneTab, 0, 2);
        PaneSelector.SelectedItem = tab switch { 1 => ContentsTab, 2 => NotesTab, _ => PagesTab };
        ShowPaneSection(tab);
    }

    /// <summary>Shows or hides the pane as the setting says; another tab may have changed it.</summary>
    private void ApplyPageListSetting()
    {
        var show = _settings.ShowPageList;
        SidePaneToggle.IsChecked = show;
        SidePane.Visibility = show && !_immersive ? Visibility.Visible : Visibility.Collapsed;
    }

    /// <summary>
    /// Full-screen reading: only the pages are shown. The bars and side pane come back when it ends;
    /// the side pane keeps its saved setting meanwhile.
    /// </summary>
    public void SetImmersive(bool immersive)
    {
        if (_immersive == immersive) return;
        _immersive = immersive;
        var chrome = immersive ? Visibility.Collapsed : Visibility.Visible;
        ToolbarRow.Visibility = chrome;
        StatusRow.Visibility = chrome;
        ApplyPageListSetting();
        if (IsSidePaneShown) SyncPageList();
    }

    private void ToggleSidePane()
    {
        var show = !IsSidePaneShown;
        _settings.ShowPageList = show;
        SidePaneToggle.IsChecked = show;
        SidePane.Visibility = show && !_immersive ? Visibility.Visible : Visibility.Collapsed;
        if (show) SyncPageList();
    }

    private void OnSidePaneToggle(object sender, RoutedEventArgs e) => ToggleSidePane();

    private void OnPaneSelectionChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        var tab = sender.SelectedItem == ContentsTab ? 1 : sender.SelectedItem == NotesTab ? 2 : 0;
        _settings.SidePaneTab = tab;
        ShowPaneSection(tab);
    }

    private void ShowPaneSection(int tab)
    {
        ThumbnailScroller.Visibility = tab == 0 ? Visibility.Visible : Visibility.Collapsed;
        ContentsPanel.Visibility = tab == 1 ? Visibility.Visible : Visibility.Collapsed;
        NotesPanel.Visibility = tab == 2 ? Visibility.Visible : Visibility.Collapsed;
        if (tab == 0) SyncPageList();
    }

    // ---------------------------------------------------------------- pages

    private void FillPageList()
    {
        var paper = PaperBrush();
        _thumbnails = _baseSizes
            .Select((size, i) =>
            {
                var scale = Math.Min(ThumbnailWidth / size.Width, ThumbnailMaxHeight / size.Height);
                return new PageThumbnail(i, size.Width * scale, size.Height * scale, paper);
            })
            .ToList();
        _currentThumbnail = null;
        Thumbnails.ItemsSource = _thumbnails;
    }

    private void ClearPageList()
    {
        Thumbnails.ItemsSource = null;
        _thumbnails = [];
        _currentThumbnail = null;
    }

    /// <summary>Marks the current page in the list and keeps it in view.</summary>
    private void SyncPageList()
    {
        if (_currentPage < 0 || _currentPage >= _thumbnails.Count) return;
        var item = _thumbnails[_currentPage];
        if (_currentThumbnail != item)
        {
            if (_currentThumbnail is not null) _currentThumbnail.IsCurrent = false;
            item.IsCurrent = true;
            _currentThumbnail = item;
        }
        if (!IsSidePaneShown || ThumbnailScroller.Visibility != Visibility.Visible) return;

        // Bring the item into view only when it is outside it, so clicking a thumbnail does not make the list jump.
        var element = Thumbnails.GetOrCreateElement(_currentPage);
        element.UpdateLayout();
        var top = element.TransformToVisual(ThumbnailScroller).TransformPoint(default).Y;
        var height = ((FrameworkElement)element).ActualHeight;
        if (top < 0 || top + height > ThumbnailScroller.ViewportHeight)
            element.StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0.3, AnimationDesired = false });
    }

    private void OnThumbnailClick(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: int page }) ScrollToPage(page);
    }

    private void OnThumbnailPrepared(ItemsRepeater sender, ItemsRepeaterElementPreparedEventArgs args)
    {
        if (args.Index >= 0 && args.Index < _thumbnails.Count && _thumbnails[args.Index] is { Image: null } item)
            _ = RenderThumbnailAsync(item);
    }

    private void OnThumbnailClearing(ItemsRepeater sender, ItemsRepeaterElementClearingEventArgs args)
    {
        // ItemsRepeater sets each element's DataContext to its item.
        if ((args.Element as FrameworkElement)?.DataContext is not PageThumbnail item) return;
        item.Generation++;
        item.Image = null;
    }

    /// <summary>Night mode changed: thumbnails take the new paper color and render again.</summary>
    private void RefreshThumbnails()
    {
        var paper = PaperBrush();
        foreach (var item in _thumbnails)
        {
            item.Paper = paper;
            if (item.Image is null) continue;
            item.Image = null;
            _ = RenderThumbnailAsync(item);
        }
    }

    private async Task RenderThumbnailAsync(PageThumbnail item)
    {
        var doc = _doc;
        if (doc is null) return;

        var generation = ++item.Generation;
        var night = _night;
        var entered = false;
        try
        {
            await _thumbnailGate.WaitAsync();
            entered = true;
            if (generation != item.Generation || doc != _doc) return; // scrolled away while queued

            var scale = XamlRoot?.RasterizationScale ?? 1;
            using var stream = new InMemoryRandomAccessStream();
            using (var page = doc.GetPage((uint)item.Index))
            {
                await page.RenderToStreamAsync(stream, new PdfPageRenderOptions
                {
                    DestinationWidth = (uint)Math.Max(1, Math.Ceiling(item.Width * scale)),
                    DestinationHeight = (uint)Math.Max(1, Math.Ceiling(item.Height * scale)),
                });
            }
            if (generation != item.Generation || doc != _doc) return;

            var bitmap = await PdfRenderService.ToImageAsync(stream, night);
            if (generation != item.Generation || doc != _doc || night != _night) return;

            item.Image = bitmap;
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Failed to render the thumbnail of page {Page}", item.Index + 1);
        }
        finally
        {
            if (entered) _thumbnailGate.Release();
        }
    }

    // ---------------------------------------------------------------- contents

    private async Task LoadOutlineAsync()
    {
        if (_text is not { } text) return;
        var outline = await text.GetOutlineAsync();
        if (_closed || text != _text) return;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_closed) return;
            OutlineTree.ItemsSource = outline;
            OutlineTree.Visibility = outline.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            OutlineEmpty.Visibility = outline.Count > 0 ? Visibility.Collapsed : Visibility.Visible;
        });
    }

    private void OnOutlineInvoked(TreeView sender, TreeViewItemInvokedEventArgs args)
    {
        if (args.InvokedItem is not OutlineItem { Page: { } page } item || _doc is null) return;
        GoToDestination(page, item.Top);
    }

    // ---------------------------------------------------------------- notes

    private void RefreshNotes()
    {
        var notes = _bookmarks.Select(NoteItem.From)
            .Concat(_highlights.Values.SelectMany(list => list).Select(NoteItem.From))
            .OrderBy(n => n.Page)
            .ThenBy(n => n.IsBookmark ? 0 : 1)
            .ThenBy(n => n.Highlight?.Start ?? 0)
            .ToList();
        NotesList.ItemsSource = notes;
        NotesEmpty.Visibility = notes.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void OnNoteClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is not NoteItem note || _doc is null) return;
        if (note.Highlight is { } h) _ = ScrollToTextAsync(h.Page, h.Start, h.End);
        else ScrollToPage(note.Page);
    }

    private void OnDeleteNote(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is not NoteItem note) return;
        if (note.Highlight is { } h) _ = RemoveHighlightAsync(h);
        else _ = RemoveBookmarkAsync(note.Id);
    }

    /// <summary>Scrolls so a stretch of a page's text sits in the upper third of the window.</summary>
    private async Task ScrollToTextAsync(int page, int start, int end)
    {
        if (_text is not { } text || page < 0 || page >= PageCount) return;
        var pageText = await text.GetAsync(page);
        if (text != _text || _doc is null) return;
        if (pageText.Highlight(start, end).Take(1).ToList() is not [var box])
        {
            ScrollToPage(page);
            return;
        }
        var y = Math.Min(DisplayedY(box.Left, box.Top), DisplayedY(box.Right, box.Bottom));
        Pages.UpdateLayout();
        ScrollToOffset(_tops[page] + y * PageHeight(page) - Scroller.ViewportHeight / 3);
    }
}
