using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using PdfReader.Localization;
using PdfReader.Models;
using PdfReader.Services;
using PdfReader.ViewModels;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;

namespace PdfReader;

public sealed partial class MainWindow : Window
{
    private readonly IDocumentOpener _opener = App.Services.GetRequiredService<IDocumentOpener>();
    private readonly IWindowStateService _windowState = App.Services.GetRequiredService<IWindowStateService>();

    public MainViewModel ViewModel { get; } = App.Services.GetRequiredService<MainViewModel>();

    /// <summary>Open documents; the tab bar binds to its <see cref="IDocumentTabService.Tabs"/>.</summary>
    public IDocumentTabService TabService { get; } = App.Services.GetRequiredService<IDocumentTabService>();

    public MainWindow()
    {
        InitializeComponent();

        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);
        AppWindow.SetIcon("Assets/AppIcon.ico");

        // The NavigationView's built-in Settings entry only exists once its template is applied.
        NavView.Loaded += (_, _) => LocalizeSettingsItem();

        _windowState.Attach(this);
        _windowState.RestoreBounds();
        _windowState.FullScreenChanged += (_, _) => OnFullScreenChanged();

        App.Services.GetRequiredService<INavigationService>().Attach(ContentFrame);
        ContentFrame.Navigated += OnFrameNavigated;
        ViewModel.Navigate("home");

        TabService.ActiveChanged += (_, _) => ShowActiveDocument();
        TabService.Tabs.CollectionChanged += OnTabsChanged;
        Closed += (_, _) => TabService.SaveSession();
        TabService.RestoreSession(); // shows the tab that was in front last time, if any
    }

    /// <summary>The built-in Settings entry has its own OS-language caption and accessible name; use ours.</summary>
    private void LocalizeSettingsItem()
    {
        if (NavView.SettingsItem is not NavigationViewItem item) return;
        Loc.SetContent(item, "nav.settings");
        Loc.SetAutomationName(item, "nav.settings");
    }

    // ---------------------------------------------------------------- layout

    /// <summary>Below this width the Open button drops its label; the navigation bar overflows on its own.</summary>
    private const double CompactWidth = 860;

    private void OnRootSizeChanged(object sender, SizeChangedEventArgs e) =>
        OpenLabel.Visibility = e.NewSize.Width < CompactWidth ? Visibility.Collapsed : Visibility.Visible;

    // ---------------------------------------------------------------- search

    private CancellationTokenSource? _searchCts;

    private void OnSearchShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        SearchBox.Focus(FocusState.Keyboard);
        args.Handled = true;
    }

    /// <summary>Suggests library documents as the user types; a newer query cancels the one still running.</summary>
    private async void OnSearchTextChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason != AutoSuggestionBoxTextChangeReason.UserInput) return;

        _searchCts?.Cancel();
        var cts = _searchCts = new CancellationTokenSource();
        try
        {
            var results = await ViewModel.SearchAsync(sender.Text, cts.Token);
            if (!cts.IsCancellationRequested) sender.ItemsSource = results;
        }
        catch (OperationCanceledException) { }
    }

    /// <summary>Opens the chosen suggestion, or the best match when Enter is pressed without choosing one.</summary>
    private async void OnSearchQuerySubmitted(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args)
    {
        var document = args.ChosenSuggestion as PdfDocumentInfo
            ?? (await ViewModel.SearchAsync(args.QueryText)).FirstOrDefault();
        if (document is null) return;

        _searchCts?.Cancel();
        sender.Text = string.Empty;
        sender.ItemsSource = null;
        await ViewModel.OpenAsync(document);
    }

    private void OnOpenShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        ViewModel.OpenPdfCommand.Execute(null);
        args.Handled = true;
    }

    private void OnToggleFullScreen(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        _windowState.ToggleFullScreen();
        args.Handled = true;
    }

    private void OnEscape(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (!_windowState.IsFullScreen) return;
        _windowState.SetFullScreen(false);
        args.Handled = true;
    }

    private bool _syncingSelection;
    private object? _pageMenuItem; // the navigation bar entry of the page in the Frame

    /// <summary>Remembers which navigation bar entry belongs to the page shown in the Frame.</summary>
    private void OnFrameNavigated(object sender, Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        _pageMenuItem = e.SourcePageType.Name switch
        {
            nameof(Views.SettingsPage) => NavView.SettingsItem,
            nameof(Views.LibraryPage) => FindMenuItem(e.Parameter?.ToString()?.ToLowerInvariant()),
            nameof(Views.HomePage) => FindMenuItem("home"),
            _ => null,
        };
        SyncSidebarSelection();
    }

    /// <summary>The navigation bar highlights the page's entry, or nothing while a document is in front.</summary>
    private void SyncSidebarSelection()
    {
        _syncingSelection = true;
        try { NavView.SelectedItem = TabService.ActiveTab is null ? _pageMenuItem : null; }
        finally { _syncingSelection = false; }
    }

    // ---------------------------------------------------------------- tabs

    private bool _syncingTabs;

    /// <summary>Puts the active tab's viewer in front of the page, or shows the page when no tab is active.</summary>
    private void ShowActiveDocument()
    {
        var viewer = TabService.ActiveViewer;
        DocumentHost.Child = viewer; // a hidden tab's viewer leaves the tree, so it stops reacting to input
        DocumentHost.Visibility = viewer is null ? Visibility.Collapsed : Visibility.Visible;
        ContentFrame.Visibility = viewer is null ? Visibility.Visible : Visibility.Collapsed;

        SyncTabSelection();
        SyncSidebarSelection();
        ApplyImmersive();
    }

    private void OnFullScreenChanged()
    {
        ApplyImmersive();
        if (_windowState.IsFullScreen) return;

        // Back from full screen Windows draws its own caption frame again, seen as a light strip across the top.
        // Right after the presenter switch the window has not settled yet, so this waits until it has: then the
        // content is extended into the title bar once more and Windows is made to recalculate the frame.
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, RepairFrame);
    }

    private void RepairFrame()
    {
        if (_windowState.IsFullScreen) return;

        ExtendsContentIntoTitleBar = false;
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);

        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        SetWindowPos(hwnd, IntPtr.Zero, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOOWNERZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }

    private const uint SWP_NOSIZE = 0x0001, SWP_NOMOVE = 0x0002, SWP_NOZORDER = 0x0004,
        SWP_NOACTIVATE = 0x0010, SWP_FRAMECHANGED = 0x0020, SWP_NOOWNERZORDER = 0x0200;

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    [return: System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.Bool)]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int x, int y, int cx, int cy, uint flags);

    private Views.ViewerPage? _immersiveViewer;

    /// <summary>
    /// In full screen with a document in front, only the document's pages are shown: the title bar, navigation
    /// bar, tabs and the viewer's own toolbar are hidden. F11 or Esc brings them back.
    /// </summary>
    private void ApplyImmersive()
    {
        var viewer = TabService.ActiveViewer;
        var immersive = _windowState.IsFullScreen && viewer is not null;

        var chrome = immersive ? Visibility.Collapsed : Visibility.Visible;
        AppTitleBar.Visibility = chrome;
        TabBar.Visibility = chrome;
        NoticeBars.Visibility = chrome;
        NavView.IsPaneVisible = !immersive;

        if (_immersiveViewer is not null && _immersiveViewer != viewer) _immersiveViewer.SetImmersive(false);
        viewer?.SetImmersive(immersive);
        _immersiveViewer = immersive ? viewer : null;
    }

    private void SyncTabSelection()
    {
        _syncingTabs = true;
        try { TabBar.SelectedItem = TabService.ActiveTab; }
        finally { _syncingTabs = false; }
    }

    /// <summary>
    /// TabView moves its selection by itself when tabs are added, removed or reordered; the tab service decides
    /// what is active, so those changes are ignored and the selection is put back once TabView is done.
    /// </summary>
    private void OnTabsChanged(object? sender, System.Collections.Specialized.NotifyCollectionChangedEventArgs e)
    {
        _syncingTabs = true;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, SyncTabSelection);
    }

    private void OnTabSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_syncingTabs) return;
        if (TabBar.SelectedItem is DocumentTab tab) TabService.Activate(tab);
        else SyncTabSelection();
    }

    /// <summary>A click on the selected tab while a page is in front brings the document back.</summary>
    private void OnTabTapped(object sender, TappedRoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.DataContext is DocumentTab tab) TabService.Activate(tab);
    }

    private void OnTabCloseRequested(TabView sender, TabViewTabCloseRequestedEventArgs args)
    {
        if (args.Item is DocumentTab tab) TabService.Close(tab);
    }

    private void OnAddTab(TabView sender, object args) => _ = _opener.PickAndOpenAsync();

    private void OnCloseTabShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (TabService.ActiveTab is not { } tab) return;
        TabService.Close(tab);
        args.Handled = true;
    }

    private void OnNextTabShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        TabService.Cycle(1);
        args.Handled = true;
    }

    private void OnPreviousTabShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        TabService.Cycle(-1);
        args.Handled = true;
    }

    private NavigationViewItem? FindMenuItem(string? tag) =>
        NavView.MenuItems.OfType<NavigationViewItem>().FirstOrDefault(i => (i.Tag as string) == tag);

    private void OnSelectionChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        if (_syncingSelection || args.SelectedItem is null) return;
        var tag = args.IsSettingsSelected ? "settings" : (args.SelectedItemContainer?.Tag as string ?? "home");
        ViewModel.Navigate(tag);
    }

    private void OnDragOver(object sender, DragEventArgs e)
    {
        if (e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = DataPackageOperation.Copy;
            e.DragUIOverride.Caption = Loc.Get("toolbar.open");
        }
    }

    private async void OnDrop(object sender, DragEventArgs e)
    {
        if (!e.DataView.Contains(StandardDataFormats.StorageItems)) return;

        var deferral = e.GetDeferral();
        try
        {
            var items = await e.DataView.GetStorageItemsAsync();
            await _opener.OpenAsync(items.OfType<StorageFile>().Select(f => f.Path));
        }
        finally
        {
            deferral.Complete();
        }
    }
}
