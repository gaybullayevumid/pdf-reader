namespace PdfReader.Core;

/// <summary>
/// How a new highlight combines with the ones already on a page, so highlights never pile up on the same text:
/// a selection that is already fully highlighted removes those highlights; otherwise the selection and every
/// highlight it touches become one highlight. Ranges are glyph ranges [Start, End).
/// </summary>
public static class HighlightRules
{
    public static bool Overlaps((int Start, int End) a, (int Start, int End) b) => a.Start < b.End && b.Start < a.End;

    /// <summary>True when every glyph of <paramref name="range"/> is inside one of <paramref name="highlights"/>.</summary>
    public static bool Covers(IEnumerable<(int Start, int End)> highlights, (int Start, int End) range)
    {
        if (range.End <= range.Start) return false;
        var reached = range.Start;
        foreach (var h in highlights.OrderBy(h => h.Start))
        {
            if (h.Start > reached) break; // a gap before this highlight
            reached = Math.Max(reached, h.End);
            if (reached >= range.End) return true;
        }
        return false;
    }

    /// <summary>The single range covering the selection and every highlight it overlaps.</summary>
    public static (int Start, int End) Merge(IEnumerable<(int Start, int End)> touched, (int Start, int End) range)
    {
        var (start, end) = range;
        foreach (var h in touched)
        {
            start = Math.Min(start, h.Start);
            end = Math.Max(end, h.End);
        }
        return (start, end);
    }
}
