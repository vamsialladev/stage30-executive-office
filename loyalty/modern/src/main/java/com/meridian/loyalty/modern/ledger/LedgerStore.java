package com.meridian.loyalty.modern.ledger;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.events.Outbox;
import com.meridian.loyalty.modern.rules.BatchOutcome;
import com.meridian.loyalty.modern.rules.BatchOutcome.NewTransaction;
import com.meridian.loyalty.modern.rules.BatchOutcome.Posting;
import com.meridian.loyalty.modern.rules.KnownLedger;
import com.meridian.loyalty.modern.rules.StateFile;
import com.meridian.loyalty.modern.rules.StateFile.Expiry;
import com.meridian.loyalty.modern.rules.StateFile.Used;
import com.meridian.loyalty.modern.rules.TransactionRecord;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** The SQL for used IDs, ledger entries and balances. */
@Repository
public class LedgerStore {

    /** What the rules need to know, and the row numbers of the IDs in it. */
    record Loaded(KnownLedger known, Map<String, Long> rowNumbers) {
    }

    record Active(String memberId, long points, LocalDate lastActivity) {
    }

    /** The parts of the ledger, by where they came from, and the whole. */
    public record Sums(long takenOver, long expiry, long all) {
    }

    private static final int ROWS_PER_CALL = 1000;

    private final JdbcTemplate jdbc;
    private final Outbox outbox;
    private final Drills drills;

    LedgerStore(JdbcTemplate jdbc, Outbox outbox, Drills drills) {
        this.jdbc = jdbc;
        this.outbox = outbox;
        this.drills = drills;
    }

    /** Loads the IDs, targets and members that appear in these lines. */
    Loaded load(List<String> lines) {
        Set<String> ids = new HashSet<>();
        Set<String> members = new HashSet<>();
        for (String line : lines) {
            String[] fields = line.split(",", -1);
            if (fields.length == TransactionRecord.FIELDS) {
                TransactionRecord record = TransactionRecord.of(fields, 0);
                ids.add(record.txnId());
                ids.add(record.reversesTxnId());
                members.add(record.memberId());
            }
        }
        Loaded loaded = new Loaded(new KnownLedger(), new HashMap<>());
        jdbc.query("""
                SELECT t.id, t.txn_id, t.type, t.member_id, t.amount, t.currency, t.points,
                       t.event_time, t.reverses_txn_id, t.status, e.points AS posted_points,
                       EXISTS (SELECT 1 FROM ledger_entries r
                               WHERE r.reverses_transaction_id = t.id) AS reversed
                FROM unnest(CAST(? AS text[])) AS wanted (txn_id)
                JOIN transactions t ON t.txn_id = wanted.txn_id
                LEFT JOIN ledger_entries e ON e.transaction_id = t.id
                """, row -> {
            addTransaction(loaded, row);
        }, (Object) ids.toArray(String[]::new));
        jdbc.query("""
                SELECT member_id, points FROM balances WHERE member_id = ANY (CAST(? AS text[]))
                """, row -> {
            loaded.known().setBalance(row.getString("member_id"), row.getLong("points"));
        }, (Object) members.toArray(String[]::new));
        return loaded;
    }

    private static void addTransaction(Loaded loaded, ResultSet row) throws SQLException {
        TransactionRecord record = recordOf(row);
        loaded.rowNumbers().put(record.txnId(), row.getLong("id"));
        if (row.getString("status").equals("posted")) {
            loaded.known().addPosted(record, row.getLong("posted_points"),
                    row.getBoolean("reversed"));
        } else {
            loaded.known().addRejected(record);
        }
    }

    static TransactionRecord recordOf(ResultSet row) throws SQLException {
        return new TransactionRecord(row.getString("txn_id"), row.getString("type"),
                row.getString("member_id"), row.getString("amount"), row.getString("currency"),
                row.getString("points"), row.getString("event_time"),
                row.getString("reverses_txn_id"));
    }

    /** Writes the used IDs, the ledger entries and their events. */
    void write(String batchId, BatchOutcome outcome, Map<String, Long> rowNumbers) {
        writeTransactions(batchId, outcome.newTransactions(), rowNumbers);
        List<Posting> postings = outcome.postings();
        int half = postings.size() / 2;
        writePostings(batchId, postings.subList(0, half), rowNumbers);
        drills.afterHalfOfThePostings();
        writePostings(batchId, postings.subList(half, postings.size()), rowNumbers);
    }

    private void writeTransactions(String batchId, List<NewTransaction> transactions,
                                   Map<String, Long> rowNumbers) {
        List<Long> numbers = nextNumbers("transactions", transactions.size());
        List<Object[]> rows = new ArrayList<>();
        for (int i = 0; i < transactions.size(); i++) {
            NewTransaction one = transactions.get(i);
            TransactionRecord record = one.record();
            rowNumbers.put(record.txnId(), numbers.get(i));
            rows.add(new Object[] {numbers.get(i), batchId, one.line(), record.txnId(),
                    record.type(), record.memberId(), record.amount(), record.currency(),
                    record.points(), record.eventTime(), record.reversesTxnId(),
                    one.reason() == null ? "posted" : "rejected",
                    one.reason() == null ? null : one.reason().name()});
        }
        insert("""
                INSERT INTO transactions (id, batch_id, line, txn_id, type, member_id, amount,
                    currency, points, event_time, reverses_txn_id, status, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, rows);
    }

    private void writePostings(String batchId, List<Posting> postings,
                               Map<String, Long> rowNumbers) {
        List<Long> numbers = nextNumbers("ledger_entries", postings.size());
        List<Object[]> rows = new ArrayList<>();
        for (int i = 0; i < postings.size(); i++) {
            Posting posting = postings.get(i);
            TransactionRecord record = posting.record();
            // Only a drill repeats a posting. It has to leave the unique keys empty.
            Long own = posting.repeated() ? null : rowNumbers.get(record.txnId());
            Long target = posting.repeated() || !record.is(TransactionRecord.REVERSE)
                    ? null : rowNumbers.get(record.reversesTxnId());
            rows.add(new Object[] {numbers.get(i), own, target, batchId, posting.line(),
                    record.memberId(), record.type(), posting.points(),
                    posting.level() == null ? null : posting.level().name(), record.eventTime()});
        }
        insert("""
                INSERT INTO ledger_entries (id, transaction_id, reverses_transaction_id, batch_id,
                    line, member_id, entry_type, points, level, event_time)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS timestamptz))
                """, rows);
        outbox.addPosted(numbers, postings);
    }

    /** Writes the expiry entries of a run and their events. The points are negative. */
    void writeExpired(String month, List<Balance> expired) {
        List<Long> numbers = nextNumbers("ledger_entries", expired.size());
        List<Object[]> rows = new ArrayList<>();
        Map<String, Long> pointsByMember = new LinkedHashMap<>();
        for (int i = 0; i < expired.size(); i++) {
            Balance one = expired.get(i);
            rows.add(new Object[] {numbers.get(i), one.memberId(), one.points(), month});
            pointsByMember.put(one.memberId(), one.points());
        }
        insert("""
                INSERT INTO ledger_entries (id, member_id, entry_type, points, expiry_month)
                VALUES (?, ?, 'EXPIRY', ?, ?)
                """, rows);
        outbox.addExpired(numbers, month, pointsByMember);
    }

    /** Writes what another system posted before. Its events were sent there, so none are added. */
    void writeTakenOver(StateFile state) {
        List<Long> numbers = nextNumbers("transactions", state.used().size());
        Map<String, Long> rowNumbers = new HashMap<>();
        List<Object[]> transactions = new ArrayList<>();
        for (int i = 0; i < state.used().size(); i++) {
            TransactionRecord record = state.used().get(i).record();
            rowNumbers.put(record.txnId(), numbers.get(i));
            transactions.add(new Object[] {numbers.get(i), record.txnId(), record.type(),
                    record.memberId(), record.amount(), record.currency(), record.points(),
                    record.eventTime(), record.reversesTxnId(),
                    state.used().get(i).posted() ? "posted" : "rejected"});
        }
        insert("""
                INSERT INTO transactions (id, txn_id, type, member_id, amount, currency, points,
                    event_time, reverses_txn_id, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, transactions);

        List<Object[]> entries = new ArrayList<>();
        for (Used one : state.used()) {
            if (one.posted()) {
                TransactionRecord record = one.record();
                Long target = record.is(TransactionRecord.REVERSE)
                        ? rowNumbers.get(record.reversesTxnId()) : null;
                entries.add(new Object[] {rowNumbers.get(record.txnId()), target,
                        record.memberId(), record.type(), one.points(), record.eventTime()});
            }
        }
        insert("""
                INSERT INTO ledger_entries (transaction_id, reverses_transaction_id, member_id,
                    entry_type, points, event_time, origin)
                VALUES (?, ?, ?, ?, ?, CAST(? AS timestamptz), 'legacy')
                """, entries);
        insert("""
                INSERT INTO ledger_entries (member_id, entry_type, points, expiry_month, origin)
                VALUES (?, 'EXPIRY', ?, ?, 'legacy')
                """, state.expiries().stream().map(one -> new Object[] {one.memberId(),
                one.points(), one.month()}).toList());
    }

    /** True if one of these IDs is used here, or one of these members has a posting here. */
    boolean knowsAnyOf(StateFile state) {
        String[] ids = state.used().stream().map(one -> one.record().txnId())
                .toArray(String[]::new);
        String[] members = state.members().toArray(String[]::new);
        return Boolean.TRUE.equals(jdbc.queryForObject("""
                SELECT EXISTS (SELECT 1 FROM unnest(CAST(? AS text[])) AS wanted (txn_id)
                               JOIN transactions t ON t.txn_id = wanted.txn_id)
                    OR EXISTS (SELECT 1 FROM ledger_entries
                               WHERE member_id = ANY (CAST(? AS text[])))
                """, Boolean.class, ids, members));
    }

    /** All used IDs, by ID in byte order. */
    List<Used> used() {
        return jdbc.query("""
                SELECT t.txn_id, t.type, t.member_id, t.amount, t.currency, t.points, t.event_time,
                       t.reverses_txn_id, t.status, coalesce(e.points, 0) AS posted_points
                FROM transactions t LEFT JOIN ledger_entries e ON e.transaction_id = t.id
                ORDER BY t.txn_id COLLATE "C"
                """, (row, index) -> new Used(recordOf(row),
                row.getString("status").equals("posted"), row.getLong("posted_points")));
    }

    /** All expiry entries, by month and then member. */
    List<Expiry> expiries() {
        return jdbc.query("""
                SELECT expiry_month, member_id, points FROM ledger_entries
                WHERE expiry_month IS NOT NULL
                ORDER BY expiry_month COLLATE "C", member_id COLLATE "C"
                """, (row, index) -> new Expiry(row.getString("expiry_month"),
                row.getString("member_id"), row.getLong("points")));
    }

    /** True if an activity has no date, because an earlier release of this program posted it. */
    boolean missesAnEventTime() {
        return Boolean.TRUE.equals(jdbc.queryForObject("""
                SELECT EXISTS (SELECT 1 FROM ledger_entries
                               WHERE entry_type IN ('EARN', 'REDEEM') AND event_time IS NULL)
                """, Boolean.class));
    }

    /** Members with points above zero, by member, with the date of their latest activity. */
    List<Active> positiveBalances() {
        return jdbc.query("""
                SELECT member_id, points, last_activity FROM balances
                WHERE points > 0 ORDER BY member_id COLLATE "C"
                """, (row, index) -> new Active(row.getString("member_id"), row.getLong("points"),
                row.getObject("last_activity", LocalDate.class)));
    }

    private void insert(String sql, List<Object[]> rows) {
        for (int from = 0; from < rows.size(); from += ROWS_PER_CALL) {
            jdbc.batchUpdate(sql, rows.subList(from, Math.min(from + ROWS_PER_CALL, rows.size())));
        }
    }

    /** Row numbers in rising order, taken before the insert because other rows point to them. */
    private List<Long> nextNumbers(String table, int howMany) {
        return jdbc.queryForList("""
                SELECT nextval(pg_get_serial_sequence(?, 'id')) AS number
                FROM generate_series(1, ?) ORDER BY number
                """, Long.class, table, howMany);
    }

    /** Everyone who ever had a posting, by member in byte order. */
    public List<Balance> balances() {
        return jdbc.query("""
                SELECT member_id, points FROM balances ORDER BY member_id COLLATE "C"
                """,(row, index) -> new Balance(row.getString("member_id"), row.getLong("points")));
    }

    /** The date of the latest posted earning or redemption, as text. */
    public Optional<String> lastActivity(String memberId) {
        return Optional.ofNullable(jdbc.queryForObject("""
                SELECT max(left(t.event_time, 10) COLLATE "C")
                FROM ledger_entries e JOIN transactions t ON t.id = e.transaction_id
                WHERE e.member_id = ? AND t.type IN ('EARN', 'REDEEM')
                """, String.class, memberId));
    }

    public Optional<Balance> balance(String memberId) {
        return jdbc.query("SELECT member_id, points FROM balances WHERE member_id = ?",
                (row, index) -> new Balance(row.getString("member_id"), row.getLong("points")),
                memberId).stream().findFirst();
    }

    public Sums sums() {
        return jdbc.queryForObject("""
                SELECT CAST(coalesce(sum(points) FILTER (
                           WHERE origin = 'legacy' AND entry_type <> 'EXPIRY'), 0) AS bigint)
                           AS taken_over,
                       CAST(coalesce(sum(points) FILTER (
                           WHERE entry_type = 'EXPIRY'), 0) AS bigint) AS expiry,
                       CAST(coalesce(sum(points), 0) AS bigint) AS everything
                FROM ledger_entries
                """, (row, index) -> new Sums(row.getLong("taken_over"), row.getLong("expiry"),
                row.getLong("everything")));
    }

    public long sumOfEntries() {
        return number("SELECT CAST(coalesce(sum(points), 0) AS bigint) FROM ledger_entries");
    }

    public long numberOfEntries() {
        return number("SELECT count(*) FROM ledger_entries");
    }

    private long number(String sql) {
        return jdbc.queryForObject(sql, Long.class);
    }
}
