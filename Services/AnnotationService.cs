using PdfReader.Database;
using PdfReader.Models;

namespace PdfReader.Services;

/// <summary>Bookmarks and highlights of documents, stored locally in the app database.</summary>
public interface IAnnotationService
{
    Task<IReadOnlyList<Bookmark>> GetBookmarksAsync(string path);
    Task<Bookmark> AddBookmarkAsync(string path, int page, string title);
    Task RemoveBookmarkAsync(long id);

    Task<IReadOnlyList<Highlight>> GetHighlightsAsync(string path);
    Task<Highlight> AddHighlightAsync(string path, int page, int start, int end, string text);
    Task RemoveHighlightAsync(long id);
}

public sealed class AnnotationService(AppDatabase database) : IAnnotationService
{
    public Task<IReadOnlyList<Bookmark>> GetBookmarksAsync(string path) =>
        Task.Run<IReadOnlyList<Bookmark>>(() =>
        {
            using var connection = database.Open();
            using var command = connection.CreateCommand();
            command.CommandText = "SELECT id, page, title, created FROM bookmarks WHERE document_path = $path ORDER BY page, id";
            command.Parameters.AddWithValue("$path", path);
            using var reader = command.ExecuteReader();
            var result = new List<Bookmark>();
            while (reader.Read())
                result.Add(new Bookmark(reader.GetInt64(0), reader.GetInt32(1), reader.GetString(2),
                    DateTimeOffset.FromUnixTimeSeconds(reader.GetInt64(3))));
            return result;
        });

    public Task<Bookmark> AddBookmarkAsync(string path, int page, string title) =>
        Task.Run(() =>
        {
            var now = DateTimeOffset.UtcNow;
            using var connection = database.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                INSERT INTO bookmarks (document_path, page, title, created) VALUES ($path, $page, $title, $now);
                SELECT last_insert_rowid();
                """;
            command.Parameters.AddWithValue("$path", path);
            command.Parameters.AddWithValue("$page", page);
            command.Parameters.AddWithValue("$title", title);
            command.Parameters.AddWithValue("$now", now.ToUnixTimeSeconds());
            return new Bookmark(Convert.ToInt64(command.ExecuteScalar()), page, title, now);
        });

    public Task RemoveBookmarkAsync(long id) => Delete("DELETE FROM bookmarks WHERE id = $id", id);

    public Task<IReadOnlyList<Highlight>> GetHighlightsAsync(string path) =>
        Task.Run<IReadOnlyList<Highlight>>(() =>
        {
            using var connection = database.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                SELECT id, page, start_glyph, end_glyph, text, created FROM highlights
                WHERE document_path = $path ORDER BY page, start_glyph
                """;
            command.Parameters.AddWithValue("$path", path);
            using var reader = command.ExecuteReader();
            var result = new List<Highlight>();
            while (reader.Read())
                result.Add(new Highlight(reader.GetInt64(0), reader.GetInt32(1), reader.GetInt32(2), reader.GetInt32(3),
                    reader.GetString(4), DateTimeOffset.FromUnixTimeSeconds(reader.GetInt64(5))));
            return result;
        });

    public Task<Highlight> AddHighlightAsync(string path, int page, int start, int end, string text) =>
        Task.Run(() =>
        {
            var now = DateTimeOffset.UtcNow;
            using var connection = database.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                INSERT INTO highlights (document_path, page, start_glyph, end_glyph, text, created)
                VALUES ($path, $page, $start, $end, $text, $now);
                SELECT last_insert_rowid();
                """;
            command.Parameters.AddWithValue("$path", path);
            command.Parameters.AddWithValue("$page", page);
            command.Parameters.AddWithValue("$start", start);
            command.Parameters.AddWithValue("$end", end);
            command.Parameters.AddWithValue("$text", text);
            command.Parameters.AddWithValue("$now", now.ToUnixTimeSeconds());
            return new Highlight(Convert.ToInt64(command.ExecuteScalar()), page, start, end, text, now);
        });

    public Task RemoveHighlightAsync(long id) => Delete("DELETE FROM highlights WHERE id = $id", id);

    private Task Delete(string sql, long id) =>
        Task.Run(() =>
        {
            using var connection = database.Open();
            using var command = connection.CreateCommand();
            command.CommandText = sql;
            command.Parameters.AddWithValue("$id", id);
            command.ExecuteNonQuery();
        });
}
