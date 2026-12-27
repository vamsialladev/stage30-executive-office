package com.meridian.loyalty.modern;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import com.meridian.loyalty.modern.RunningService.Reply;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

@NeedsDatabase
class BatchServiceTest {

    private static final String AT = "2027-01-04T09:00:00Z";
    private static final String EARN_100 = "A,EARN,MC-000001,100.00,USD,," + AT + ",";
    /** The points differ from the example in the contract. See NOTES.md, "The example summary". */
    private static final String SUMMARY_120 = "{\"records\":120,\"posted\":79,\"ignored\":8,"
            + "\"rejected\":33,\"points_before\":0,\"points_posted\":13205,\"points_after\":13205}";

    private RunningService service;

    @BeforeEach
    void start() throws IOException {
        service = new RunningService("");
    }

    @AfterEach
    void stop() {
        service.close();
    }

    private static String batch120() throws IOException {
        return Files.readString(RunningService.CONTRACT.resolve("batch_120.csv"));
    }

    private long rows(String table) {
        return service.database.number("SELECT count(*) FROM " + table);
    }

    private void assertRefused(Reply reply, int status, String code) {
        assertThat(reply.status()).isEqualTo(status);
        assertThat(reply.body()).startsWith("{\"error\":{\"code\":\"" + code + "\",\"message\":\"");
        assertThat(reply.contentType()).startsWith("application/json");
    }

    private void assertNothingWritten() {
        for (String table : List.of("batches", "batch_files", "transactions", "ledger_entries",
                "outbox")) {
            assertThat(rows(table)).as(table).isZero();
        }
    }

    @Test
    void theBatchOf120() throws IOException {
        Reply reply = service.post("/v1/batches", "b-120", batch120());
        assertThat(reply.status()).isEqualTo(201);
        assertThat(reply.body()).isEqualTo("{\"batch_id\":\"b-120\"," + SUMMARY_120.substring(1));

        List<String> files = service.files("b-120");
        assertThat(files.get(0)).startsWith("line,txn_id,member_id,type,points\n"
                + "1,T-00001,MC-000001,EARN,124\n").endsWith("\n");
        assertThat(files.get(1)).startsWith("line,txn_id,reason\n")
                .contains("\n105,T-00105,BAD_TIME\n");
        assertThat(files.get(2)).startsWith("line,txn_id\n107,T-00001\n");
        assertThat(files.get(3)).isEqualTo(service.get("/v1/balances").body());
        assertThat(files.get(4)).isEqualTo(SUMMARY_120 + "\n");

        Reply batch = service.get("/v1/batches/b-120");
        assertThat(batch.body()).startsWith(reply.body().substring(0, reply.body().length() - 1)
                + ",\"rejected_records\":[{\"line\":").contains(
                "{\"line\":105,\"txn_id\":\"T-00105\",\"reason\":\"BAD_TIME\"}");
        assertThat(service.get("/v1/reconciliation").body()).startsWith(
                "{\"reconciled\":true,\"records\":120,\"posted\":79,\"ignored\":8,\"rejected\":33,");
    }

    @Test
    void theSameRequestTwice() {
        Reply first = service.batch("k", EARN_100);
        Reply second = service.batch("k", EARN_100);
        assertThat(first.status()).isEqualTo(201);
        assertThat(second.status()).isEqualTo(200);
        assertThat(second.body()).isEqualTo(first.body());
        assertThat(rows("ledger_entries")).isEqualTo(1);
    }

    @Test
    void theSameKeyWithOtherContent() {
        service.batch("k", EARN_100);
        assertRefused(service.batch("k", "B,EARN,MC-000001,1.00,USD,," + AT + ","), 409,
                "KEY_CONFLICT");
        assertThat(rows("transactions")).isEqualTo(1);
    }

    @Test
    void laterBatchesKnowTheEarlierOnes() {
        service.batch("one", EARN_100, "Z,REVERSE,MC-000001,,,," + AT + ",LATE");
        service.batch("two", EARN_100, "A,EARN,MC-000001,1.00,USD,," + AT + ",",
                "LATE,EARN,MC-000001,7.00,USD,," + AT + ",",
                "R,REVERSE,MC-000001,,,," + AT + ",A", "S,REVERSE,MC-000001,,,," + AT + ",Z",
                "T,REDEEM,MC-000001,,,8," + AT + ",");
        service.batch("three", "U,REVERSE,MC-000001,,,," + AT + ",A");
        List<String> two = service.files("two");
        assertThat(two.get(0)).isEqualTo("line,txn_id,member_id,type,points\n"
                + "3,LATE,MC-000001,EARN,7\n4,R,MC-000001,REVERSE,-100\n");
        assertThat(two.get(1)).isEqualTo("line,txn_id,reason\n2,A,ID_CONFLICT\n"
                + "5,S,TARGET_NOT_POSTED\n6,T,INSUFFICIENT_BALANCE\n");
        assertThat(two.get(2)).isEqualTo("line,txn_id\n1,A\n");
        assertThat(two.get(4)).contains("\"points_before\":100,\"points_posted\":-93,"
                + "\"points_after\":7");
        assertThat(service.files("three").get(1)).contains("1,U,ALREADY_REVERSED\n");
        assertThat(service.files("one").get(3)).as("unchanged").contains("MC-000001,100\n");
    }

    @Test
    void anyTextIsAnId() {
        String longId = "\u00e9\"\\".repeat(5000);
        assertThat(service.batch("k", longId + ",EARN,MC-000001,1.00,USD,," + AT + ",",
                "R,REVERSE,MC-000001,,,," + AT + "," + longId, longId + ",EARN,,,,,,").body())
                .contains("\"posted\":2,\"ignored\":0,\"rejected\":1");
        assertThat(service.batch("k2", longId + ",EARN,MC-000001,1.00,USD,," + AT + ",").body())
                .contains("\"ignored\":1");
    }

    @Test
    void anEmptyBatchIsValid() {
        assertThat(service.batch("k").body()).contains("\"records\":0,\"posted\":0");
        assertThat(service.files("k").get(3)).isEqualTo("member_id,points\n");
    }

    @Test
    void refusalsOfOneBatch() {
        assertRefused(service.batch(null, EARN_100), 400, "MISSING_KEY");
        assertRefused(service.batch("a b", EARN_100), 400, "MISSING_KEY");
        assertRefused(service.batch("x".repeat(81), EARN_100), 400, "MISSING_KEY");
        assertRefused(service.post("/v1/batches", "k", "wrong\n"), 422, "BAD_FILE");
        byte[] large = new byte[5 * 1024 * 1024 + 1];
        assertRefused(service.post("/v1/batches", "k", large), 413, "TOO_LARGE");
        assertRefused(service.post("/v1/batches", "k", new byte[20_000_000]), 413, "TOO_LARGE");
        assertNothingWritten();
        assertThat(service.batch("x".repeat(80), EARN_100).status()).isEqualTo(201);
    }

    @Test
    void whatIsNotThere() {
        for (String path : List.of("/", "/v1", "/v1/nothing", "/v1/batches/none",
                "/v1/batches/none/files/postings.csv", "/v1/balances/MC-000001", "/error")) {
            assertRefused(service.get(path), 404, "NOT_FOUND");
        }
        assertRefused(service.get("/v1/a%2Fb"), 400, "BAD_REQUEST");
        service.batch("k", EARN_100);
        assertRefused(service.get("/v1/batches/k/files/other.csv"), 404, "NOT_FOUND");
        assertRefused(service.get("/v1/batches"), 405, "METHOD_NOT_ALLOWED");
    }

    @Test
    void oneBalanceAndHealth() {
        service.batch("k", EARN_100, "B,EARN,MC-000001,1.00,USD,,2026-05-06T09:00:00Z,",
                "C,REVERSE,MC-000001,,,,2028-01-01T00:00:00Z,A");
        assertThat(service.get("/v1/balances/MC-000001").body()).isEqualTo(
                "{\"member_id\":\"MC-000001\",\"points\":1,\"last_activity\":\"2027-01-04\"}");
        assertThat(service.get("/v1/health").body()).startsWith("{\"status\":\"UP\",\"java\":\"21")
                .contains("\"rules_version\":\"1.0\",\"drill\":\"\",\"ledger_entries\":3");
    }

    @Test
    void theDatabaseProtectsTheLedger() {
        service.batch("k", EARN_100, "R,REVERSE,MC-000001,,,," + AT + ",A");
        for (String change : List.of("UPDATE ledger_entries SET points = 1",
                "DELETE FROM ledger_entries", "TRUNCATE ledger_entries CASCADE",
                "UPDATE batch_files SET content = ''")) {
            assertThatThrownBy(() -> service.database.execute(change)).as(change)
                    .hasMessageContaining("only grows");
        }
        String insert = "INSERT INTO ledger_entries (member_id, entry_type, points, %s) "
                + "SELECT member_id, entry_type, points, %s FROM ledger_entries WHERE %s";
        assertThatThrownBy(() -> service.database.execute(insert.formatted("transaction_id",
                "transaction_id", "entry_type = 'EARN'")))
                .hasMessageContaining("ledger_one_posting_per_transaction");
        assertThatThrownBy(() -> service.database.execute(insert.formatted(
                "reverses_transaction_id", "reverses_transaction_id", "entry_type = 'REVERSE'")))
                .hasMessageContaining("ledger_one_reversal_per_target");
        assertThatThrownBy(() -> service.database.execute("INSERT INTO transactions (txn_id, type,"
                + " member_id, amount, currency, points, event_time, reverses_txn_id, status)"
                + " VALUES ('A', '', '', '', '', '', '', '', 'rejected')"))
                .hasMessageContaining("transactions_txn_id_once");
        assertThat(rows("ledger_entries")).isEqualTo(2);
    }

    private static String event(String record) {
        String[] fields = record.split(",", -1);
        String[] names = RunningService.HEADER.strip().split(",");
        StringBuilder json = new StringBuilder("{\"event_type\":\"loyalty.transaction\","
                + "\"schema_version\":1,\"event_id\":\"E\",\"record\":{");
        for (int i = 0; i < names.length; i++) {
            json.append(i == 0 ? "" : ",").append('"').append(names[i]).append("\":\"")
                    .append(fields[i]).append('"');
        }
        return json.append("}}").toString();
    }

    @Test
    void eventsGiveTheSameFilesAsTheBatch() throws IOException {
        service.post("/v1/batches", "k", batch120());
        List<String> expected = service.files("k");
        String events = batch120().lines().skip(1).map(BatchServiceTest::event)
                .collect(Collectors.joining("\n"));
        try (RunningService other = new RunningService("")) {
            assertThat(other.post("/v1/events", "e", events).status()).isEqualTo(201);
            assertThat(other.post("/v1/events", "e", events).status()).isEqualTo(200);
            assertThat(other.files("e")).isEqualTo(expected);
        }
    }

    @Test
    void oneBadEventRefusesTheFile() {
        String good = event(EARN_100);
        assertRefused(service.post("/v1/events", "e",
                good + "\n" + good.replace("\"USD\"", "5")), 422, "BAD_FILE");
        assertRefused(service.post("/v1/events", "e",
                good + "\n" + good.replace(":1,", ":2,")), 422, "UNKNOWN_EVENT_VERSION");
        assertNothingWritten();
    }

    @Test
    void theOutboxIsWrittenWithTheLedgerAndPublishedOnce() throws IOException {
        service.batch("k", EARN_100, "B,EARN,MC-000002,x,USD,," + AT + ",",
                "C,REDEEM,MC-000001,,,40," + AT + ",");
        assertThat(service.database.number("SELECT count(*) FROM outbox o JOIN ledger_entries e"
                + " ON e.id = o.ledger_entry_id AND o.xmin = e.xmin")).isEqualTo(2);
        assertThat(service.post("/v1/outbox/publish", null, "").body())
                .isEqualTo("{\"published\":2}");
        assertThat(service.post("/v1/outbox/publish", null, "").body())
                .isEqualTo("{\"published\":0}");
        assertThat(Files.readString(service.broker.resolve("loyalty.points-posted.v1.ndjson")))
                .isEqualTo("""
                {"event_type":"loyalty.points-posted","schema_version":1,"event_id":"posted-A",\
                "txn_id":"A","member_id":"MC-000001","points":100}
                {"event_type":"loyalty.points-posted","schema_version":1,"event_id":"posted-C",\
                "txn_id":"C","member_id":"MC-000001","points":-40}
                """);
    }

    @Test
    void withoutTheDirectoryNothingChanges() throws IOException {
        service.stop();
        service.directory = Files.createTempDirectory("mock-directory");
        service.start("");
        assertRefused(service.batch("k", EARN_100), 503, "DIRECTORY_UNAVAILABLE");
        Path answers = service.directory;
        Files.copy(RunningService.DIRECTORY.resolve("NOT_FOUND.xml"),
                answers.resolve("NOT_FOUND.xml"));
        Files.writeString(answers.resolve("MC-000002.xml"), "broken");
        assertRefused(service.batch("k", EARN_100, "B,EARN,MC-000002,1.00,USD,," + AT + ","), 503,
                "DIRECTORY_UNAVAILABLE");
        assertNothingWritten();
        assertThat(service.batch("k", EARN_100).body()).contains("\"rejected\":1");
    }

    @Test
    void withoutTheDatabaseTheAnswerComesSoon() throws InterruptedException {
        service.batch("k", EARN_100);
        service.database.makeUnavailable();
        long start = System.nanoTime();
        assertRefused(service.batch("k2", "B,EARN,MC-000001,1.00,USD,," + AT + ","), 503,
                "DATABASE_UNAVAILABLE");
        assertRefused(service.get("/v1/health"), 503, "DATABASE_UNAVAILABLE");
        assertThat(System.nanoTime() - start).isLessThan(10_000_000_000L);
        service.database.makeAvailable();
        // The pool pauses between its tries to connect, so the first answers can still be 503.
        long backAgain = System.nanoTime() + 15_000_000_000L;
        while (service.get("/v1/health").status() != 200) {
            assertThat(System.nanoTime()).isLessThan(backAgain);
            Thread.sleep(200);
        }
        assertThat(rows("batches")).isEqualTo(1);
    }

    @Test
    void simultaneousBatchesWaitForEachOther() {
        service.batch("start", EARN_100);
        List<CompletableFuture<Reply>> replies = IntStream.range(0, 20)
                .mapToObj(i -> CompletableFuture.supplyAsync(() -> service.batch("k" + i,
                        "R" + i + ",REDEEM,MC-000001,,,60," + AT + ","))).toList();
        List<Reply> answers = replies.stream().map(CompletableFuture::join).toList();
        assertThat(answers).allMatch(reply -> reply.status() == 201);
        assertThat(answers).filteredOn(reply -> reply.body().contains("\"posted\":1,")).hasSize(1);
        assertThat(service.get("/v1/balances/MC-000001").body()).contains("\"points\":40,");
    }

    @Test
    void theSameRequestAtTheSameTimePostsOnce() {
        List<CompletableFuture<Reply>> replies = IntStream.range(0, 8)
                .mapToObj(i -> CompletableFuture.supplyAsync(() -> service.batch("k", EARN_100)))
                .toList();
        assertThat(replies.stream().map(reply -> reply.join().status()).sorted().toList())
                .containsExactly(200, 200, 200, 200, 200, 200, 200, 201);
        assertThat(rows("ledger_entries")).isEqualTo(1);
    }

    @ParameterizedTest
    @CsvSource(delimiter = ';', value = {
            "half-up; B,EARN,MC-000001,100.50,USD,,2027-01-04T09:00:00Z,; 200; 201",
            "early-reversal-dropped; B,REVERSE,MC-000001,,,,2027-01-04T09:00:00Z,A; 0; 100",
            "overdraft-allowed; B,REDEEM,MC-000001,,,500,2027-01-04T09:00:00Z,; 100; -400",
            "replay-posted-twice; A,EARN,MC-000001,100.00,USD,,2027-01-04T09:00:00Z,; 100; 200"})
    void drillsThatChangePoints(String drill, String record, long normal, long withDrill)
            throws IOException {
        service.batch("k", record, EARN_100);
        assertThat(service.get("/v1/balances").body()).endsWith("MC-000001," + normal + "\n");
        try (RunningService drilled = new RunningService(drill)) {
            assertThat(drilled.get("/v1/health").body()).contains("\"drill\":\"" + drill + "\"");
            drilled.batch("k", record, EARN_100);
            assertThat(drilled.get("/v1/balances").body())
                    .endsWith("MC-000001," + withDrill + "\n");
        }
    }

    @Test
    void drillReplayPostedTwiceInALaterBatch() throws IOException {
        try (RunningService drilled = new RunningService("replay-posted-twice")) {
            drilled.batch("one", EARN_100);
            assertThat(drilled.batch("two", EARN_100).body()).contains("\"posted\":1");
            assertThat(drilled.files("two").get(0)).contains("1,A,MC-000001,EARN,100\n");
        }
    }

    @Test
    void drillChecksReordered() throws IOException {
        try (RunningService drilled = new RunningService("checks-reordered")) {
            drilled.batch("k", "A,EARN,,x,USD,," + AT + ",");
            assertThat(drilled.files("k").get(1)).contains("1,A,BAD_AMOUNT\n");
        }
    }

    @Test
    void aCrashInABatchLeavesNothing() throws Exception {
        assertThat(service.crash("crash-in-batch", "/v1/batches", "k", batch120())).isEqualTo(137);
        assertNothingWritten();
        assertThat(service.post("/v1/batches", "k", batch120()).body()).contains(
                SUMMARY_120.substring(1));
    }

    @Test
    void aCrashAfterPublishingSendsTheEventsAgain() throws Exception {
        service.batch("k", EARN_100);
        assertThat(service.crash("crash-after-publish", "/v1/outbox/publish", "k", ""))
                .isEqualTo(137);
        assertThat(service.post("/v1/outbox/publish", null, "").body())
                .isEqualTo("{\"published\":1}");
        List<String> sent = Files.readAllLines(
                service.broker.resolve("loyalty.points-posted.v1.ndjson"));
        assertThat(sent).hasSize(2);
        assertThat(sent.get(0)).isEqualTo(sent.get(1));
        assertThat(rows("ledger_entries")).isEqualTo(1);
    }

    @Test
    void aSecondStartAndANewerSchema() throws Exception {
        service.batch("one", EARN_100);
        service.stop();
        service.database.execute("INSERT INTO flyway_schema_history (installed_rank, version,"
                + " description, type, script, checksum, installed_by, execution_time, success)"
                + " VALUES (99, '99', 'later', 'SQL', 'V99__later.sql', 1, 'x', 1, true)");
        service.database.execute("ALTER TABLE ledger_entries ADD COLUMN later_empty text,"
                + " ADD COLUMN later_default text NOT NULL DEFAULT 'x'");
        service.start("");
        assertThat(service.batch("two", "B,EARN,MC-000001,1.00,USD,," + AT + ",").status())
                .isEqualTo(201);
        assertThat(service.get("/v1/balances").body()).isEqualTo("member_id,points\nMC-000001,101\n");
        assertThat(service.get("/v1/health").body()).contains("\"schema_version\":99");
    }
}
