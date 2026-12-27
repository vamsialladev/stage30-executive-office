package com.meridian.loyalty.modern.ledger;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

import com.meridian.loyalty.modern.rules.StateFile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** The SQL for expiry runs, one for each month, and the entries of one run. */
@Repository
class ExpiryRunStore {

    private final JdbcTemplate jdbc;

    ExpiryRunStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    Optional<ExpiryRun> find(String month) {
        return jdbc.query("SELECT month, run_date, members, points FROM expiry_runs WHERE month = ?",
                (row, index) -> new ExpiryRun(row.getString("month"),
                        row.getObject("run_date", LocalDate.class), row.getInt("members"),
                        row.getLong("points")), month).stream().findFirst();
    }

    /** Does nothing if the month is there already: the first run stands. */
    void addIfNew(ExpiryRun run) {
        jdbc.update("""
                INSERT INTO expiry_runs (month, run_date, members, points) VALUES (?, ?, ?, ?)
                ON CONFLICT (month) DO NOTHING
                """, run.month(), run.runDate(), run.members(), run.points());
    }

    List<Balance> entries(String month) {
        return jdbc.query("""
                SELECT member_id, points FROM ledger_entries
                WHERE expiry_month = ? ORDER BY member_id COLLATE "C"
                """, (row, index) -> new Balance(row.getString("member_id"), row.getLong("points")),
                month);
    }

    List<StateFile.Run> all() {
        return jdbc.query("SELECT month, run_date FROM expiry_runs ORDER BY month COLLATE \"C\"",
                (row, index) -> new StateFile.Run(row.getString("month"),
                        row.getObject("run_date", LocalDate.class)));
    }
}
