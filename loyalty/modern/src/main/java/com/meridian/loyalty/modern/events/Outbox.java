package com.meridian.loyalty.modern.events;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.meridian.loyalty.modern.Json;
import com.meridian.loyalty.modern.rules.BatchOutcome.Posting;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/** Events that wait for the broker. They are added in the transaction of their ledger entries. */
@Repository
public class Outbox {

    record WaitingEvent(long id, String topic, String payload) {
    }

    private static final String POSTED = "loyalty.points-posted";
    private static final String EXPIRED = "loyalty.points-expired";

    private final JdbcTemplate jdbc;

    Outbox(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /** One event for each posting. The two lists have the same order. */
    public void addPosted(List<Long> ledgerEntryIds, List<Posting> postings) {
        List<Object[]> rows = new ArrayList<>();
        for (int i = 0; i < postings.size(); i++) {
            Posting posting = postings.get(i);
            Map<String, Object> event = eventOf(POSTED, "posted-" + posting.record().txnId());
            event.put("txn_id", posting.record().txnId());
            event.put("member_id", posting.record().memberId());
            event.put("points", posting.points());
            rows.add(row(ledgerEntryIds.get(i), POSTED, event));
        }
        add(rows);
    }

    /** One event for each expiry entry, given as member and negative points in the same order. */
    public void addExpired(List<Long> ledgerEntryIds, String month, Map<String, Long> expired) {
        List<Object[]> rows = new ArrayList<>();
        expired.forEach((memberId, points) -> {
            Map<String, Object> event = eventOf(EXPIRED, "expired-" + month + "-" + memberId);
            event.put("month", month);
            event.put("member_id", memberId);
            event.put("points", points);
            rows.add(row(ledgerEntryIds.get(rows.size()), EXPIRED, event));
        });
        add(rows);
    }

    private static Map<String, Object> eventOf(String type, String eventId) {
        Map<String, Object> event = new LinkedHashMap<>();
        event.put("event_type", type);
        event.put("schema_version", 1);
        event.put("event_id", eventId);
        return event;
    }

    private static Object[] row(long ledgerEntryId, String type, Map<String, Object> event) {
        return new Object[] {ledgerEntryId, type + ".v1", Json.write(event)};
    }

    private void add(List<Object[]> rows) {
        jdbc.batchUpdate("INSERT INTO outbox (ledger_entry_id, topic, payload) VALUES (?, ?, ?)",
                rows);
    }

    List<WaitingEvent> waiting() {
        return jdbc.query("""
                SELECT id, topic, payload FROM outbox WHERE published_at IS NULL ORDER BY id
                """, (row, index) -> new WaitingEvent(row.getLong("id"), row.getString("topic"),
                row.getString("payload")));
    }

    void markPublished(List<WaitingEvent> events) {
        jdbc.update("UPDATE outbox SET published_at = now() WHERE id = ANY (CAST(? AS bigint[]))",
                (Object) events.stream().map(WaitingEvent::id).toArray(Long[]::new));
    }
}
