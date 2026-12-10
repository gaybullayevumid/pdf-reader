using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using PdfReader.Models;
using PdfReader.Services;
using PdfReader.ViewModels;

namespace PdfReader.Views;

/// <summary>The drop zone at the end of the recent files grid.</summary>
public sealed class DropZoneCell
{
    public static readonly DropZoneCell Instance = new();
}

/// <summary>Picks the card template for a document and the dashed drop zone for the last cell.</summary>
public sealed partial class RecentCellSelector : DataTemplateSelector
{
    public DataTemplate? DocumentTemplate { get; set; }
    public DataTemplate? DropTemplate { get; set; }

    protected override DataTemplate? SelectTemplateCore(object item) => item is DropZoneCell ? DropTemplate : DocumentTemplate;
    protected override DataTemplate? SelectTemplateCore(object item, DependencyObject container) => SelectTemplateCore(item);
}

public sealed partial class HomePage : Page
{
    private const int RecentCount = 9; // with the drop zone, two rows of five

    public LibraryViewModel ViewModel { get; } = App.Services.GetRequiredService<LibraryViewModel>();

    public HomePage()
    {
        InitializeComponent();
        ViewModel.Refreshed += OnRefreshed;
    }

    protected override void OnNavigatedTo(NavigationEventArgs e) =>
        ViewModel.Activate(LibraryFilter.Recent, limit: RecentCount);

    protected override void OnNavigatedFrom(NavigationEventArgs e) => ViewModel.Deactivate();

    private void OnRefreshed(object? sender, EventArgs e)
    {
        RecentGrid.ItemsSource = ViewModel.Documents.Cast<object>().Append(DropZoneCell.Instance).ToList();
        SeeAllLink.Visibility = ViewModel.Documents.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        _ = ViewModel.LoadThumbnailsAsync(200, XamlRoot?.RasterizationScale ?? 1);
    }

    private async void OnDocumentClick(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is PdfDocumentInfo doc) await ViewModel.OpenAsync(doc);
    }

    private void OnOpenItem(object sender, RoutedEventArgs e) => OnDocumentClick(sender, e);

    private async void OnFavoriteItem(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is PdfDocumentInfo doc) await ViewModel.ToggleFavoriteAsync(doc);
    }

    private async void OnRemoveItem(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is not PdfDocumentInfo doc) return;
        await ViewModel.RemoveAsync(doc);
        OnRefreshed(this, EventArgs.Empty);
    }

    private void OnDropZoneClick(object sender, RoutedEventArgs e) => ViewModel.PickCommand.Execute(null);

    private async void OnResume(object sender, RoutedEventArgs e)
    {
        if (ViewModel.Continue is { } doc) await ViewModel.OpenAsync(doc);
    }

    private void OnContinueTapped(object sender, TappedRoutedEventArgs e) => OnResume(sender, e);
}
