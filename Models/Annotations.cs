using PdfReader.Localization;

namespace PdfReader.Models;

/// <summary>A page the reader marked to come back to.</summary>
public sealed record Bookmark(long Id, int Page, string Title, DateTimeOffset Created);

/// <summary>A stretch of text the reader highlighted: glyphs [Start, End) of a page's text layer.</summary>
public sealed record Highlight(long Id, int Page, int Start, int End, string Text, DateTimeOffset Created);

/// <summary>One row of the Notes pane: a bookmark or a highlight.</summary>
public sealed class NoteItem
{
    private NoteItem(long id, bool isBookmark, int page, string title, Highlight? highlight)
    {
        Id = id;
        IsBookmark = isBookmark;
        Page = page;
        Title = title;
        Highlight = highlight;
    }

    public static NoteItem From(Bookmark b) => new(b.Id, true, b.Page, b.Title, null);
    public static NoteItem From(Highlight h) => new(h.Id, false, h.Page, h.Text, h);

    public long Id { get; }
    public bool IsBookmark { get; }
    public int Page { get; }
    public string Title { get; }
    public Highlight? Highlight { get; }

    public string Glyph => IsBookmark ? "\uE8A4" : "\uE7E6";
    public string PageText => Loc.Format("viewer.page", Page + 1);
    public string KindText => Loc.Get(IsBookmark ? "notes.bookmark" : "notes.highlight");
}

/// <summary>An entry of the document outline (table of contents).</summary>
public sealed class OutlineItem(string title, int? page, double? top, IReadOnlyList<OutlineItem> children)
{
    public string Title { get; } = title;

    /// <summary>Zero-based target page; null for entries that only group others.</summary>
    public int? Page { get; } = page;

    /// <summary>Destination top in PDF points from the bottom of the page, when the outline gives one.</summary>
    public double? Top { get; } = top;

    public IReadOnlyList<OutlineItem> Children { get; } = children;
}
