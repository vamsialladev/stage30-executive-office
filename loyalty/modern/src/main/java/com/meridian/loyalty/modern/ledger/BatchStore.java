package com.meridian.loyalty.modern.ledger;

import java.nio.charset.StandardCharsets;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** The SQL for batches and their stored output files. */
@Repository
public class BatchStore {

    record Stored(String contentSha256, Summary summary) {
    }

    /** The sums over all batches. */
    public record Totals(long records, long posted, long ignored, long rejected,
                         long pointsPosted) {
    }

    private final JdbcTemplate jdbc;

    BatchStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    Optional<Stored> find(String id) {
        return jdbc.query("""
                SELECT content_sha256, records, posted, ignored, rejected, points_before,
                       points_posted, points_after
                FROM batches WHERE id = ?
                """, (row, index) -> new Stored(row.getString("content_sha256"), summaryOf(row)), id)
                .stream().findFirst();
    }

    private static Summary summaryOf(ResultSet row) throws SQLException {
        return new Summary(row.getInt("records"), row.getInt("posted"), row.getInt("ignored"),
                row.getInt("rejected"), row.getLong("points_before"),
                row.getLong("points_posted"), row.getLong("points_after"));
    }

    void add(String id, String source, String contentSha256, Summary summary) {
        jdbc.update("""
                INSERT INTO batches (id, source, content_sha256, records, posted, ignored,
                    rejected, points_before, points_posted, points_after)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, id, source, contentSha256, summary.records(), summary.posted(),
                summary.ignored(), summary.rejected(), summary.pointsBefore(),
                summary.pointsPosted(), summary.pointsAfter());
    }

    void addFiles(String id, Map<String, String> files) {
        jdbc.batchUpdate("INSERT INTO batch_files (batch_id, name, content) VALUES (?, ?, ?)",
                files.entrySet().stream().map(file -> new Object[] {id, file.getKey(),
                        file.getValue().getBytes(StandardCharsets.UTF_8)}).toList());
    }

    Optional<byte[]> file(String id, String name) {
        List<byte[]> found = jdbc.query(
                "SELECT content FROM batch_files WHERE batch_id = ? AND name = ?",
                (row, index) -> row.getBytes("content"), id, name);
        return found.stream().findFirst();
    }

    public Totals totals() {
        return jdbc.queryForObject("""
                SELECT coalesce(sum(records), 0) AS records, coalesce(sum(posted), 0) AS posted,
                       coalesce(sum(ignored), 0) AS ignored, coalesce(sum(rejected), 0) AS rejected,
                       CAST(coalesce(sum(points_posted), 0) AS bigint) AS points_posted
                FROM batches
                """, (row, index) -> new Totals(row.getLong("records"), row.getLong("posted"),
                row.getLong("ignored"), row.getLong("rejected"), row.getLong("points_posted")));
    }
}
