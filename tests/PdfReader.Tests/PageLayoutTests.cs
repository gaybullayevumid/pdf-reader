using PdfReader.Core;

namespace PdfReader.Tests;

public class PageLayoutTests
{
    private static readonly (double W, double H)[] Pages = [(100, 200), (100, 200), (100, 300)];

    [Fact]
    public void Continuous_stacks_pages_with_gaps()
    {
        var layout = PageLayout.Build(Pages, zoom: 1, ViewMode.Continuous, 500, 400, padding: 10, gap: 5);
        Assert.Equal([10, 215, 420], layout.Tops);
        Assert.Equal(10 + 200 + 5 + 200 + 5 + 300 + 10, layout.Total);
        Assert.Equal(200, layout.Lefts[0]); // centered on the 500 wide viewport
    }

    [Fact]
    public void Two_pages_share_a_row()
    {
        var layout = PageLayout.Build(Pages, zoom: 1, ViewMode.TwoPages, 500, 400, padding: 10, gap: 5);
        Assert.Equal(layout.Tops[0], layout.Tops[1]);
        Assert.Equal(10 + 200 + 5, layout.Tops[2]);
        Assert.Equal(layout.Lefts[0] + 100 + 5, layout.Lefts[1]);
        Assert.Equal(0, layout.PageAt(layout.Tops[1] + 50)); // the row's first page
        Assert.Equal(2, layout.PageAt(layout.Tops[2] + 1));
    }

    [Fact]
    public void Single_page_gives_each_page_a_full_viewport()
    {
        var layout = PageLayout.Build(Pages, zoom: 1, ViewMode.SinglePage, 500, 600, padding: 10, gap: 5);
        Assert.Equal([10, 610, 1210], layout.Tops);
        Assert.Equal(1800, layout.Total);
    }

    [Fact]
    public void Max_row_width_counts_both_pages_and_the_gap() =>
        Assert.Equal(205, PageLayout.MaxRowWidth(Pages, ViewMode.TwoPages, gap: 5));

    [Fact]
    public void Wide_content_widens_the_canvas()
    {
        var layout = PageLayout.Build(Pages, zoom: 10, ViewMode.Continuous, 500, 400, padding: 10, gap: 5);
        Assert.Equal(1020, layout.Width);
        Assert.Equal(10, layout.Lefts[0]);
    }
}
