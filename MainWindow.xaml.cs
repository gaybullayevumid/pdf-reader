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
        SetTitleBar(DragRegion);
        AppWindow.SetIcon("Assets/AppIcon.ico");
        AppWindow.TitleBar.PreferredHeightOption = Microsoft.UI.Windowing.TitleBarHeightOption.Standard;
        Activated += (_, _) => UpdateCaptionInsets();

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
        ShowActiveDocument();
        Loc.Service.LanguageChanged += (_, _) => UpdateHeaderTitle();
    }

    /// <summary>The built-in Settings entry has its own OS-language caption and accessible name; use ours.</summary>
    private void LocalizeSettingsItem()
    {
        UpdateHeaderTitle();
        if (NavView.SettingsItem is not NavigationViewItem item) return;
        Loc.SetContent(item, "nav.settings");
        Loc.SetAutomationName(item, "nav.settings");
    }

    // ---------------------------------------------------------------- layout

    /// <summary>Below this width the Open button drops its label and the search box narrows.</summary>
    private const double CompactWidth = 900;

    private void OnRootSizeChanged(object sender, SizeChangedEventArgs e)
    {
        var compact = e.NewSize.Width < CompactWidth;
        OpenLabel.Visibility = compact ? Visibility.Collapsed : Visibility.Visible;
        SearchBox.Width = compact ? Math.Clamp(e.NewSize.Width - 360, 160, 380) : 380;
        UpdateCaptionInsets();
    }

    /// <summary>Keeps the tabs clear of the system caption buttons (minimize, maximize, close).</summary>
    private void UpdateCaptionInsets()
    {
        var scale = Root.XamlRoot?.RasterizationScale ?? 1;
        var bar = AppWindow.TitleBar;
        TitleBarRow.Padding = new Thickness(bar.LeftInset / scale, 0, bar.RightInset / scale, 0);
    }

    /// <summary>Caption button glyphs follow the app theme, which may differ from the Windows one.</summary>
    private void OnThemeChanged(FrameworkElement sender, object args)
    {
        var dark = Root.ActualTheme == ElementTheme.Dark;
        var bar = AppWindow.TitleBar;
        var transparent = Microsoft.UI.Colors.Transparent;
        bar.ButtonBackgroundColor = transparent;
        bar.ButtonInactiveBackgroundColor = transparent;
        bar.ButtonForegroundColor = dark ? Microsoft.UI.Colors.White : Microsoft.UI.Colors.Black;
        bar.ButtonInactiveForegroundColor = dark
            ? Windows.UI.Color.FromArgb(255, 150, 150, 150)
            : Windows.UI.Color.FromArgb(255, 110, 110, 110);
        bar.ButtonHoverBackgroundColor = dark
            ? Windows.UI.Color.FromArgb(24, 255, 255, 255)
            : Windows.UI.Color.FromArgb(24, 0, 0, 0);
        bar.ButtonHoverForegroundColor = bar.ButtonForegroundColor;
        bar.ButtonPressedBackgroundColor = dark
            ? Windows.UI.Color.FromArgb(40, 255, 255, 255)
            : Windows.UI.Color.FromArgb(40, 0, 0, 0);
        bar.ButtonPressedForegroundColor = bar.ButtonForegroundColor;
    }

    /// <summary>TabView's "+" button has a generic tooltip; ours names the action and its shortcut.</summary>
    private void OnTabBarLoaded(object sender, RoutedEventArgs e)
    {
        if (FindChild<Button>(TabBar, "AddButton") is not { } add) return;
        Loc.SetToolTip(add, "toolbar.open.tip");
        Loc.SetAutomationName(add, "toolbar.open");
    }

    private static T? FindChild<T>(DependencyObject parent, string name) where T : FrameworkElement
    {
        for (var i = 0; i < Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChild(parent, i);
            if (child is T match && match.Name == name) return match;
            if (FindChild<T>(child, name) is { } found) return found;
        }
        return null;
    }

    // ---------------------------------------------------------------- search

    private CancellationTokenSource? _searchCts;

    /// <summary>Ctrl+K: shows the library (leaving the document open in its tab) and puts the cursor in its search box.</summary>
    private void OnSearchShortcut(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (_windowState.IsFullScreen) _windowState.SetFullScreen(false);
        TabService.Deactivate();
        if (ContentFrame.SourcePageType == typeof(Views.SettingsPage)) ViewModel.Navigate("home");
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () => SearchBox.Focus(FocusState.Keyboard));
        args.Handled = true;
    }

    private void OnHomeTab(object sender, RoutedEventArgs e) => TabService.Deactivate();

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

    /// <summary>Selects the navigation entry of the page shown in the Frame and titles the header after it.</summary>
    private void OnFrameNavigated(object sender, Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        var tag = e.SourcePageType.Name switch
        {
            nameof(Views.SettingsPage) => "settings",
            nameof(Views.LibraryPage) => (e.Parameter as LibraryFilter?) switch
            {
                LibraryFilter.All => "all",
                LibraryFilter.Favorites => "favorites",
                LibraryFilter.Bookmarks => "bookmarks",
                _ => "recent",
            },
            _ => "home",
        };
        _pageTag = tag;
        _pageMenuItem = tag == "settings" ? NavView.SettingsItem : FindMenuItem(tag);
        LibraryHeader.Visibility = tag == "settings" ? Visibility.Collapsed : Visibility.Visible;
        UpdateHeaderTitle();
        SyncSidebarSelection();
    }

    private string _pageTag = "home";

    private void UpdateHeaderTitle() => HeaderTitle.Text = Loc.Get($"nav.{_pageTag}");

    private void SyncSidebarSelection()
    {
        _syncingSelection = true;
        try { NavView.SelectedItem = _pageMenuItem; }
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
        NavView.Visibility = viewer is null ? Visibility.Visible : Visibility.Collapsed;

        // The Home tab looks selected while the library is in front.
        var home = viewer is null;
        HomeIndicator.Visibility = home ? Visibility.Visible : Visibility.Collapsed;
        HomeTab.Background = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources[
            home ? "SubtleFillColorSecondaryBrush" : "SubtleFillColorTransparentBrush"];

        SyncTabSelection();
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
        SetTitleBar(DragRegion);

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
        TitleBarRow.Visibility = chrome;
        NoticeBars.Visibility = chrome;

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
