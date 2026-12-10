using PdfReader.Core;

namespace PdfReader.Tests;

public class HighlightRulesTests
{
    [Fact]
    public void A_selection_inside_one_highlight_is_covered() =>
        Assert.True(HighlightRules.Covers([(0, 10)], (2, 8)));

    [Fact]
    public void Adjacent_highlights_cover_the_range_together() =>
        Assert.True(HighlightRules.Covers([(5, 10), (0, 5)], (1, 9)));

    [Fact]
    public void A_gap_or_an_overhang_is_not_covered()
    {
        Assert.False(HighlightRules.Covers([(0, 4), (6, 10)], (0, 10)));
        Assert.False(HighlightRules.Covers([(0, 10)], (5, 12)));
        Assert.False(HighlightRules.Covers([], (0, 1)));
    }

    [Fact]
    public void Merge_spans_the_selection_and_the_touched_highlights() =>
        Assert.Equal((0, 20), HighlightRules.Merge([(0, 6), (15, 20)], (4, 17)));

    [Fact]
    public void Touching_end_to_end_is_not_an_overlap() =>
        Assert.False(HighlightRules.Overlaps((0, 5), (5, 9)));
}
