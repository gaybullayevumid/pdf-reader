using CommunityToolkit.Mvvm.ComponentModel;
using PdfReader.Localization;

namespace PdfReader.Models;

public sealed partial class PdfDocumentInfo : ObservableObject
{
    public required string Path { get; init; }
    public required string Name { get; init; }
    public long SizeBytes { get; init; }
    public DateTimeOffset LastOpened { get; init; }
    public int LastPage { get; init; }
    public int PageCount { get; init; }
    public double Zoom { get; init; } = 1;

    /// <summary>0 = fixed zoom, 1 = fit width, 2 = fit page.</summary>
    public int FitMode { get; init; } = 1;

    public Core.ViewMode ViewMode { get; init; }
    public int Rotation { get; init; }

    /// <summary>How the document was last shown, to reopen it the same way.</summary>
    public Core.ViewState LastView => new(
        Page: Math.Clamp(LastPage, 0, Math.Max(0, PageCount - 1)),
        Zoom: Zoom > 0 ? Zoom : 1,
        FitWidth: FitMode == 1,
        FitPage: FitMode == 2,
        Mode: ViewMode,
        Rotation: Rotation);

    /// <summary>Thumbnail for library cards; filled in by the page that shows it.</summary>
    [ObservableProperty]
    public partial Microsoft.UI.Xaml.Media.ImageSource? Thumbnail { get; set; }

    /// <summary>Second line of a library card: where reading stopped, or the folder for unread files.</summary>
    public string CardSubtitle => HasProgress ? PageProgressText : Folder;

    /// <summary>"Page 12 of 240 · 5%" on the Continue reading card; "Not started yet" before the first read.</summary>
    public string ContinueText => HasProgress ? ProgressText : Loc.Get("doc.notStarted");

    public string PageProgressText => HasProgress
        ? Loc.Format("doc.pageOf", Math.Clamp(LastPage, 0, PageCount - 1) + 1, PageCount)
        : string.Empty;

    [ObservableProperty]
    public partial bool IsFavorite { get; set; }

    public bool Exists => File.Exists(Path);

    public string Folder => System.IO.Path.GetDirectoryName(Path) ?? string.Empty;

    public string Details => Loc.Format("doc.details", FormatSize(SizeBytes),
        LastOpened.LocalDateTime.ToString("g", Loc.Service.Culture));

    /// <summary>False until the document has been opened in the viewer and its page count is known.</summary>
    public bool HasProgress => PageCount > 0;

    /// <summary>Share of the document read, counting the page the reader stopped at as read.</summary>
    public int ProgressPercent => HasProgress ? (Math.Clamp(LastPage, 0, PageCount - 1) + 1) * 100 / PageCount : 0;

    public string ProgressText => HasProgress
        ? Loc.Format("doc.progress", Math.Clamp(LastPage, 0, PageCount - 1) + 1, PageCount, ProgressPercent)
        : string.Empty;

    private static string FormatSize(long bytes) => bytes switch
    {
        < 1024 => Loc.Format("size.b", bytes),
        < 1024 * 1024 => Loc.Format("size.kb", (bytes / 1024.0).ToString("0.#", Loc.Service.Culture)),
        _ => Loc.Format("size.mb", (bytes / (1024.0 * 1024.0)).ToString("0.#", Loc.Service.Culture)),
    };
}
