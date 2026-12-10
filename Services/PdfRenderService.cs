using System.Runtime.InteropServices.WindowsRuntime;
using Microsoft.Extensions.Logging;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Data.Pdf;
using Windows.Graphics.Imaging;
using Windows.Storage;
using Windows.Storage.Streams;

namespace PdfReader.Services;

/// <summary>
/// Page rendering shared by the reader and the library: turns a rendered page into an image, inverted for night
/// mode when asked, and makes the cover thumbnails of library cards.
/// </summary>
public interface IPdfRenderService
{
    /// <summary>A page of a file as a thumbnail <paramref name="width"/> DIPs wide, or null when the file cannot be read.</summary>
    Task<ImageSource?> RenderThumbnailAsync(string path, int page, double width, double scale);
}

public sealed class PdfRenderService(ILogger<PdfRenderService> logger) : IPdfRenderService
{
    private const int CacheSize = 48;

    private readonly Dictionary<string, ImageSource> _cache = [];
    private readonly Queue<string> _cacheOrder = new();
    private readonly SemaphoreSlim _gate = new(2);

    public async Task<ImageSource?> RenderThumbnailAsync(string path, int page, double width, double scale)
    {
        try
        {
            if (!File.Exists(path)) return null;
            var key = $"{path}|{File.GetLastWriteTimeUtc(path).Ticks}|{page}|{width}|{scale}";
            if (_cache.TryGetValue(key, out var cached)) return cached;

            await _gate.WaitAsync();
            try
            {
                var file = await StorageFile.GetFileFromPathAsync(path);
                var doc = await PdfDocument.LoadFromFileAsync(file);
                if (doc.PageCount == 0) return null;
                using var pdfPage = doc.GetPage((uint)Math.Clamp(page, 0, (int)doc.PageCount - 1));
                using var stream = new InMemoryRandomAccessStream();
                await pdfPage.RenderToStreamAsync(stream, new PdfPageRenderOptions
                {
                    DestinationWidth = (uint)Math.Max(1, Math.Ceiling(width * scale)),
                });
                var image = await ToImageAsync(stream, night: false);

                _cache[key] = image;
                _cacheOrder.Enqueue(key);
                while (_cacheOrder.Count > CacheSize) _cache.Remove(_cacheOrder.Dequeue());
                return image;
            }
            finally
            {
                _gate.Release();
            }
        }
        catch (Exception ex)
        {
            // Encrypted, damaged or inaccessible files simply get no thumbnail.
            logger.LogDebug(ex, "No thumbnail for {Path}", path);
            return null;
        }
    }

    /// <summary>
    /// The rendered page as an image. Night mode inverts the colors into a soft range (white paper becomes a dark
    /// gray close to the reader's background, black text a light gray) so a page does not glare in the dark.
    /// Must be called on the UI thread.
    /// </summary>
    public static async Task<ImageSource> ToImageAsync(IRandomAccessStream stream, bool night)
    {
        stream.Seek(0);
        if (!night)
        {
            var bitmap = new BitmapImage();
            await bitmap.SetSourceAsync(stream);
            return bitmap;
        }

        var decoder = await BitmapDecoder.CreateAsync(stream);
        var software = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied);
        var pixels = new byte[4 * software.PixelWidth * software.PixelHeight];
        software.CopyToBuffer(pixels.AsBuffer());
        await Task.Run(() => Invert(pixels));
        software.CopyFromBuffer(pixels.AsBuffer());

        var source = new SoftwareBitmapSource();
        await source.SetBitmapAsync(software);
        return source;
    }

    private static readonly byte[] NightMap = BuildNightMap();

    private static byte[] BuildNightMap()
    {
        var map = new byte[256];
        for (var v = 0; v < 256; v++) map[v] = (byte)(232 - v * 207 / 255); // 255 -> 25, 0 -> 232
        return map;
    }

    private static void Invert(byte[] bgra)
    {
        var map = NightMap;
        for (var i = 0; i < bgra.Length; i += 4)
        {
            bgra[i] = map[bgra[i]];
            bgra[i + 1] = map[bgra[i + 1]];
            bgra[i + 2] = map[bgra[i + 2]];
        }
    }
}
