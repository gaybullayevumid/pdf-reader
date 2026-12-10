using Microsoft.Extensions.Logging;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using PdfReader.Localization;
using Windows.System;

namespace PdfReader.Views;

/// <summary>
/// Find in the document (Ctrl+F): every page's text is searched in the background, matches are counted as they are
/// found and highlighted on the pages. Enter / F3 go to the next match, Shift+Enter / Shift+F3 to the previous one.
/// </summary>
public sealed partial class ViewerPage
{
    private readonly List<(int Page, int Start, int End)> _matches = [];
    private readonly Dictionary<int, List<int>> _matchesByPage = [];
    private int _currentMatch = -1;
    private bool _searching;
    private CancellationTokenSource? _searchCts;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _findDelay;

    private void InitializeFind()
    {
        _findDelay = DispatcherQueue.CreateTimer();
        _findDelay.Interval = TimeSpan.FromMilliseconds(250);
        _findDelay.IsRepeating = false;
        _findDelay.Tick += (_, _) => _ = SearchAsync(FindBox.Text);

        AddAccelerator(VirtualKey.F, OpenFind);
        AddAccelerator(VirtualKey.F3, () => StepMatch(1), VirtualKeyModifiers.None);
        AddAccelerator(VirtualKey.F3, () => StepMatch(-1), VirtualKeyModifiers.Shift);
    }

    private void OpenFind()
    {
        if (_doc is null) return;
        FindBar.Visibility = Visibility.Visible;

        // A short selection on one line is what the reader most likely wants to find.
        if (HasSelection && SelectionStart.Page == SelectionEnd.Page && _text?.TryGet(SelectionStart.Page) is { } pageText)
        {
            var selected = pageText.GetText(SelectionStart.Caret, SelectionEnd.Caret).Trim();
            if (selected.Length is > 0 and <= 80 && !selected.Contains('\n')) FindBox.Text = selected;
        }
        FindBox.Focus(FocusState.Keyboard);
        FindBox.SelectAll();
    }

    private void CloseFind()
    {
        FindBar.Visibility = Visibility.Collapsed;
        CancelSearch();
        ClearMatches();
        RedrawSelection();
        Scroller.Focus(FocusState.Programmatic);
    }

    private void OnFind(object sender, RoutedEventArgs e) => OpenFind();
    private void OnFindClose(object sender, RoutedEventArgs e) => CloseFind();
    private void OnFindNext(object sender, RoutedEventArgs e) => StepMatch(1);
    private void OnFindPrevious(object sender, RoutedEventArgs e) => StepMatch(-1);

    private void OnFindTextChanged(object sender, TextChangedEventArgs e)
    {
        _findDelay?.Stop();
        _findDelay?.Start();
    }

    private void OnFindBoxKeyDown(object sender, KeyRoutedEventArgs e)
    {
        switch (e.Key)
        {
            case VirtualKey.Enter:
                var shift = Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
                    .HasFlag(Windows.UI.Core.CoreVirtualKeyStates.Down);
                // A query still waiting for its delay runs now, so Enter right after typing finds it.
                if (_findDelay?.IsRunning == true)
                {
                    _findDelay.Stop();
                    _ = SearchAsync(FindBox.Text);
                }
                else
                {
                    StepMatch(shift ? -1 : 1);
                }
                break;
            case VirtualKey.Escape:
                CloseFind();
                break;
            default:
                return;
        }
        e.Handled = true;
    }

    private void CancelSearch()
    {
        _findDelay?.Stop();
        _searchCts?.Cancel();
        _searchCts = null;
        _searching = false;
    }

    private void ClearMatches()
    {
        _matches.Clear();
        _matchesByPage.Clear();
        _currentMatch = -1;
        UpdateFindCount();
    }

    private async Task SearchAsync(string query)
    {
        CancelSearch();
        ClearMatches();
        RedrawSelection();
        if (_text is not { } text || string.IsNullOrWhiteSpace(query) || _doc is null) return;

        var cts = _searchCts = new CancellationTokenSource();
        _searching = true;
        UpdateFindCount();
        var startPage = _currentPage;
        try
        {
            for (var page = 0; page < PageCount; page++)
            {
                var pageText = await text.GetAsync(page);
                if (cts.IsCancellationRequested || text != _text) return;

                var found = pageText.FindAll(query);
                if (found.Count > 0)
                {
                    var indexes = new List<int>(found.Count);
                    foreach (var (start, end) in found)
                    {
                        indexes.Add(_matches.Count);
                        _matches.Add((page, start, end));
                    }
                    _matchesByPage[page] = indexes;
                    if (page >= _shownFrom && page <= _shownTo) DrawHighlights(page);

                    // The first match at or after the page being read is shown as soon as it is found.
                    if (_currentMatch < 0 && page >= startPage) GoToMatch(indexes[0]);
                }
                if (page % 16 == 0 || found.Count > 0) UpdateFindCount();
            }

            if (_currentMatch < 0 && _matches.Count > 0) GoToMatch(0); // only before the page being read
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Search failed");
        }
        finally
        {
            if (_searchCts == cts)
            {
                _searching = false;
                UpdateFindCount();
            }
        }
    }

    private void StepMatch(int step)
    {
        if (FindBar.Visibility != Visibility.Visible) { OpenFind(); return; }
        if (_matches.Count == 0) return;
        var next = _currentMatch < 0 ? 0 : ((_currentMatch + step) % _matches.Count + _matches.Count) % _matches.Count;
        GoToMatch(next);
    }

    private void GoToMatch(int index)
    {
        var previous = _currentMatch;
        _currentMatch = index;
        var (page, start, end) = _matches[index];
        if (previous >= 0 && previous < _matches.Count && _matches[previous].Page != page) DrawHighlights(_matches[previous].Page);
        DrawHighlights(page);
        UpdateFindCount();
        _ = ScrollToMatchAsync(page, start, end);
    }

    /// <summary>Scrolls to a match only when it is not already comfortably in view.</summary>
    private async Task ScrollToMatchAsync(int page, int start, int end)
    {
        if (_text is not { } text) return;
        var pageText = await text.GetAsync(page);
        if (text != _text || _doc is null || pageText.Highlight(start, end).Take(1).ToList() is not [var box]) return;

        var y = _tops[page] + Math.Min(DisplayedY(box.Left, box.Top), DisplayedY(box.Right, box.Bottom)) * PageHeight(page);
        var top = RealOffset;
        if (y > top + 60 && y < top + Scroller.ViewportHeight - 80) return;
        Pages.UpdateLayout();
        ScrollToOffset(y - Scroller.ViewportHeight / 3);
    }

    private void UpdateFindCount()
    {
        if (FindBox.Text.Trim().Length == 0)
            FindCount.Text = string.Empty;
        else if (_matches.Count == 0)
            FindCount.Text = _searching ? "…" : Loc.Get("find.none");
        else
            FindCount.Text = $"{Math.Max(0, _currentMatch) + 1} / {_matches.Count}{(_searching ? "+" : string.Empty)}";
    }
}
