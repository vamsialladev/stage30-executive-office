package com.meridian.loyalty.modern.web;

import java.util.LinkedHashMap;
import java.util.Map;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.OneAtATime;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.events.PublishService;
import com.meridian.loyalty.modern.ledger.Balance;
import com.meridian.loyalty.modern.ledger.BatchStore;
import com.meridian.loyalty.modern.ledger.LedgerStore;
import com.meridian.loyalty.modern.ledger.OutputFiles;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/** Balances, reconciliation, the outbox and health. */
@RestController
class LedgerController {

    private static final String RULES_VERSION = "1.0";

    private final OneAtATime turn;
    private final LedgerStore ledger;
    private final BatchStore batches;
    private final PublishService publisher;
    private final Drills drills;
    private final JdbcTemplate jdbc;

    LedgerController(OneAtATime turn, LedgerStore ledger, BatchStore batches,
                     PublishService publisher, Drills drills, JdbcTemplate jdbc) {
        this.turn = turn;
        this.ledger = ledger;
        this.batches = batches;
        this.publisher = publisher;
        this.drills = drills;
        this.jdbc = jdbc;
    }

    @GetMapping("/v1/balances")
    ResponseEntity<byte[]> balances() {
        return Answers.csv(OutputFiles.balances(ledger.balances()));
    }

    @GetMapping("/v1/balances/{memberId}")
    ResponseEntity<byte[]> balance(@PathVariable String memberId) {
        return turn.look(() -> {
            Balance balance = ledger.balance(memberId).orElseThrow(() -> new Refusal(
                    Refusal.Code.NOT_FOUND, "This member never had a posting."));
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("member_id", balance.memberId());
            body.put("points", balance.points());
            body.put("last_activity", ledger.lastActivity(memberId).orElse(null));
            return Answers.json(200, body);
        });
    }

    @GetMapping("/v1/reconciliation")
    ResponseEntity<byte[]> reconciliation() {
        return turn.look(() -> {
            BatchStore.Totals totals = batches.totals();
            LedgerStore.Sums sums = ledger.sums();
            long balances = ledger.balances().stream().mapToLong(Balance::points).sum();
            boolean recordsCounted = totals.records()
                    == totals.posted() + totals.ignored() + totals.rejected();
            // The points of the batches come from their summaries, not from the ledger.
            boolean pointsCounted = sums.all() == balances
                    && sums.all() == totals.pointsPosted() + sums.takenOver() + sums.expiry();
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("reconciled", recordsCounted && pointsCounted);
            body.put("records", totals.records());
            body.put("posted", totals.posted());
            body.put("ignored", totals.ignored());
            body.put("rejected", totals.rejected());
            body.put("batch_points", totals.pointsPosted());
            body.put("taken_over_points", sums.takenOver());
            body.put("expiry_points", sums.expiry());
            body.put("ledger_points", sums.all());
            body.put("balance_points", balances);
            return Answers.json(200, body);
        });
    }

    @PostMapping("/v1/outbox/publish")
    ResponseEntity<byte[]> publish() {
        return Answers.json(200, Map.of("published", publisher.publish()));
    }

    @GetMapping("/v1/health")
    ResponseEntity<byte[]> health() {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("status", "UP");
        body.put("java", System.getProperty("java.version"));
        body.put("schema_version", jdbc.queryForObject("""
                SELECT max(CAST(version AS integer)) FROM flyway_schema_history WHERE success
                """, Integer.class));
        body.put("rules_version", RULES_VERSION);
        body.put("drill", drills.name());
        body.put("ledger_entries", ledger.numberOfEntries());
        return Answers.json(200, body);
    }
}
