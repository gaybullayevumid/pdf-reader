namespace PdfReader.Core;

/// <summary>
/// Where every page sits in the document, for each <see cref="ViewMode"/>. Pages are grouped into rows: one page per
/// row, or two side by side. Pages of a row share the same top, so the tops stay sorted for binary search.
/// Sizes are the displayed (rotated) page sizes at zoom 1; positions are in zoomed DIPs.
/// </summary>
public sealed class PageLayout
{
    private PageLayout(double[] tops, double[] lefts, double total, double width)
    {
        Tops = tops;
        Lefts = lefts;
        Total = total;
        Width = width;
    }

    public double[] Tops { get; }

    /// <summary>Left edge of each page on a canvas of <see cref="Width"/>.</summary>
    public double[] Lefts { get; }

    /// <summary>Height of the whole document, padding included.</summary>
    public double Total { get; }

    /// <summary>Width of the canvas the pages are centered on: at least the viewport, wider when zoomed in.</summary>
    public double Width { get; }

    public static int PagesPerRow(ViewMode mode) => mode == ViewMode.TwoPages ? 2 : 1;

    /// <summary>The first page of the row that holds <paramref name="page"/>.</summary>
    public static int RowStart(int page, ViewMode mode) => page - page % PagesPerRow(mode);

    /// <summary>Unzoomed width and height of the row that holds <paramref name="page"/> (the gap between two pages included).</summary>
    public static (double Width, double Height) RowSize(IReadOnlyList<(double W, double H)> sizes, ViewMode mode, int page, double gap)
    {
        var start = RowStart(page, mode);
        var end = Math.Min(sizes.Count, start + PagesPerRow(mode));
        double width = 0, height = 0;
        for (var i = start; i < end; i++)
        {
            width += sizes[i].W + (i > start ? gap : 0);
            height = Math.Max(height, sizes[i].H);
        }
        return (width, height);
    }

    /// <summary>Unzoomed width of the widest row, so "fit width" can fit every row.</summary>
    public static double MaxRowWidth(IReadOnlyList<(double W, double H)> sizes, ViewMode mode, double gap)
    {
        double max = 1;
        for (var i = 0; i < sizes.Count; i += PagesPerRow(mode)) max = Math.Max(max, RowSize(sizes, mode, i, gap).Width);
        return max;
    }

    /// <summary>
    /// Lays the pages out. In <see cref="ViewMode.SinglePage"/> every row gets at least a full viewport of height, so
    /// only one page is on screen at a time.
    /// </summary>
    public static PageLayout Build(
        IReadOnlyList<(double W, double H)> sizes,
        double zoom,
        ViewMode mode,
        double viewportWidth,
        double viewportHeight,
        double padding,
        double gap)
    {
        var count = sizes.Count;
        var tops = new double[count];
        var lefts = new double[count];
        var perRow = PagesPerRow(mode);
        var gapBetween = gap * zoom; // between two pages of a row; it scales so rows keep their proportions

        double maxRowWidth = 0;
        for (var i = 0; i < count; i += perRow) maxRowWidth = Math.Max(maxRowWidth, RowSize(sizes, mode, i, gap).Width * zoom);
        var width = Math.Max(maxRowWidth + 2 * padding, viewportWidth);

        var y = padding;
        double total = padding;
        for (var start = 0; start < count; start += perRow)
        {
            var (rowWidth, rowHeight) = RowSize(sizes, mode, start, gap);
            rowWidth *= zoom;
            rowHeight *= zoom;

            var x = Math.Max(padding, (width - rowWidth) / 2);
            for (var i = start; i < Math.Min(count, start + perRow); i++)
            {
                tops[i] = y;
                lefts[i] = x;
                x += sizes[i].W * zoom + gapBetween;
            }

            if (mode == ViewMode.SinglePage)
            {
                var slot = Math.Max(rowHeight + 2 * padding, viewportHeight);
                total = y - padding + slot;
                y = total + padding;
            }
            else
            {
                total = y + rowHeight + padding;
                y += rowHeight + gap;
            }
        }

        return new PageLayout(tops, lefts, Math.Max(total, 2 * padding), width);
    }

    /// <summary>The row-first page at a document offset: the last row whose top is at or above it.</summary>
    public int PageAt(double y)
    {
        if (Tops.Length == 0) return 0;
        var index = Array.BinarySearch(Tops, y);
        if (index < 0) index = ~index - 1;
        index = Math.Clamp(index, 0, Tops.Length - 1);
        while (index > 0 && Tops[index - 1] == Tops[index]) index--; // the first page of its row
        return index;
    }
}
