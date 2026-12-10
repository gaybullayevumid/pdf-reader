using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Logging;

namespace PdfReader.Database;

/// <summary>Owns the SQLite file and schema. Connections are short-lived (pooled by Microsoft.Data.Sqlite).</summary>
public sealed class AppDatabase
{
    private readonly string _connectionString;
    private readonly ILogger<AppDatabase> _logger;

    public AppDatabase(ILogger<AppDatabase> logger)
    {
        _logger = logger;
        var path = Path.Combine(AppPaths.DataDirectory, "pdfreader.db");
        _connectionString = new SqliteConnectionStringBuilder { DataSource = path }.ToString();
    }

    public SqliteConnection Open()
    {
        var connection = new SqliteConnection(_connectionString);
        connection.Open();
        return connection;
    }

    public void Initialize()
    {
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = """
            CREATE TABLE IF NOT EXISTS documents (
                path        TEXT PRIMARY KEY NOT NULL,
                name        TEXT NOT NULL,
                size_bytes  INTEGER NOT NULL DEFAULT 0,
                last_opened INTEGER NOT NULL,
                last_page   INTEGER NOT NULL DEFAULT 0,
                page_count  INTEGER NOT NULL DEFAULT 0,
                zoom        REAL NOT NULL DEFAULT 1.0,
                is_favorite INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS ix_documents_last_opened ON documents(last_opened DESC);

            CREATE TABLE IF NOT EXISTS bookmarks (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                document_path TEXT NOT NULL REFERENCES documents(path) ON DELETE CASCADE,
                page          INTEGER NOT NULL,
                title         TEXT NOT NULL,
                created       INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_bookmarks_document ON bookmarks(document_path, page);

            CREATE TABLE IF NOT EXISTS highlights (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                document_path TEXT NOT NULL,
                page          INTEGER NOT NULL,
                start_glyph   INTEGER NOT NULL,
                end_glyph     INTEGER NOT NULL,
                text          TEXT NOT NULL,
                created       INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_highlights_document ON highlights(document_path, page);
            """;
        command.ExecuteNonQuery();

        // Columns added after the first release; older databases get them here.
        AddColumnIfMissing(connection, "documents", "fit_mode", "INTEGER NOT NULL DEFAULT 1");
        AddColumnIfMissing(connection, "documents", "view_mode", "INTEGER NOT NULL DEFAULT 0");
        AddColumnIfMissing(connection, "documents", "rotation", "INTEGER NOT NULL DEFAULT 0");
        _logger.LogInformation("Database ready");
    }

    private static void AddColumnIfMissing(SqliteConnection connection, string table, string column, string definition)
    {
        using var check = connection.CreateCommand();
        check.CommandText = $"SELECT COUNT(*) FROM pragma_table_info('{table}') WHERE name = $name";
        check.Parameters.AddWithValue("$name", column);
        if (Convert.ToInt64(check.ExecuteScalar()) > 0) return;

        using var alter = connection.CreateCommand();
        alter.CommandText = $"ALTER TABLE {table} ADD COLUMN {column} {definition}";
        alter.ExecuteNonQuery();
    }
}
