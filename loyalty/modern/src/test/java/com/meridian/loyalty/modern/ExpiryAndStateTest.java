package com.meridian.loyalty.modern;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.nio.file.Files;
import java.util.List;

import com.meridian.loyalty.modern.RunningService.Reply;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

@NeedsDatabase
class ExpiryAndStateTest {

    private static final String OLD = "2024-06-10T09:00:00Z";
    private static final String EARN_100 = "A,EARN,MC-000001,100.00,USD,," + OLD + ",";
    private static final String REDEEM_30 = "B,REDEEM,MC-000001,,,30," + OLD + ",";

    private RunningService service;

    @BeforeEach
    void start() throws IOException {
        service = new RunningService("");
    }

    @AfterEach
    void stop() {
        service.close();
    }

    private Reply expire(String date) {
        return service.post("/v1/expiry-runs/" + date, null, "");
    }

    private Reply takeOver(String state) {
        return service.post("/v1/state", null, state);
    }

    private static void assertRefused(Reply reply, int status, String code) {
        assertThat(reply.status()).isEqualTo(status);
        assertThat(reply.body()).startsWith("{\"error\":{\"code\":\"" + code + "\",");
    }

    /** The expected figures were worked out by hand from the rules. */
    @ParameterizedTest
    @CsvSource(delimiter = ';', value = {
            "2026-02-27; 0; 0; ''; MC-000010,75",
            "2026-02-28; 1; -75; MC-000010,-75; MC-000010,0",
            "2027-01-31; 2; -1000; MC-000001,-500 MC-000003,-500; MC-000001,0 MC-000003,0"
                    + " MC-000004,0 MC-000005,-120 MC-000006,500 MC-000007,1"})
    void theSeeds(String date, int members, long points, String expired, String balances)
            throws IOException {
        service.post("/v1/batches", "seed", Files.readString(
                RunningService.CONTRACT.resolve("expiry_seed_" + date + ".csv")));
        Reply first = expire(date);
        String month = date.substring(0, 7);
        assertThat(first.status()).isEqualTo(201);
        assertThat(first.body()).isEqualTo("{\"month\":\"" + month + "\",\"run_date\":\"" + date
                + "\",\"members\":" + members + ",\"points\":" + points + "}");
        String header = "member_id,points\n";
        assertThat(service.get("/v1/expiry-runs/" + month).body())
                .isEqualTo(header + (expired.isEmpty() ? "" : expired.replace(' ', '\n') + "\n"));
        assertThat(service.get("/v1/balances").body())
                .isEqualTo(header + balances.replace(' ', '\n') + "\n");
        assertThat(service.get("/v1/reconciliation").body()).startsWith("{\"reconciled\":true,");

        Reply second = expire(month + "-28");
        assertThat(second.status()).isEqualTo(200);
        assertThat(second.body()).isEqualTo(first.body());
    }

    @Test
    void refusedDatesAndUnknownMonths() {
        for (String date : List.of("2027-02-30", "2027-01", "x", "0000-01-01", "2027-1-31",
                "2027-01-31T00:00:00Z")) {
            assertRefused(expire(date), 422, "BAD_DATE");
        }
        assertRefused(service.get("/v1/expiry-runs/2027-01"), 404, "NOT_FOUND");
        assertThat(service.database.number("SELECT count(*) FROM expiry_runs")).isZero();
    }

    @Test
    void theDatabaseStopsASecondExpiryInAMonth() {
        service.batch("k", EARN_100);
        expire("2027-01-31");
        assertThatThrownBy(() -> service.database.execute("INSERT INTO ledger_entries (member_id,"
                + " entry_type, points, expiry_month) VALUES ('MC-000001', 'EXPIRY', -5, '2027-01')"))
                .hasMessageContaining("ledger_one_expiry_per_member_and_month");
    }

    @Test
    void reversalsAfterAnExpiry() {
        service.batch("one", EARN_100, REDEEM_30);
        expire("2027-01-31");
        // The points of an old redemption come back. The month ran, so the next one takes them.
        service.batch("two", "C,REVERSE,MC-000001,,,,2027-01-31T10:00:00Z,B",
                "D,REVERSE,MC-000001,,,,2027-01-31T10:00:00Z,expired-2027-01-MC-000001");
        assertThat(service.files("two").get(1)).contains("2,D,ORPHAN_REVERSAL\n");
        assertThat(service.get("/v1/balances/MC-000001").body()).contains("\"points\":30,");
        assertThat(expire("2027-01-31").status()).isEqualTo(200);
        assertThat(service.get("/v1/balances/MC-000001").body()).contains("\"points\":30,");
        assertThat(expire("2027-02-01").body()).contains("\"members\":1,\"points\":-30");
        // The purchase is reversed after its points expired.
        service.batch("three", "E,REVERSE,MC-000001,,,,2027-02-02T10:00:00Z,A");
        assertThat(service.get("/v1/balances/MC-000001").body()).isEqualTo("{\"member_id\":"
                + "\"MC-000001\",\"points\":-100,\"last_activity\":\"2024-06-10\"}");
        assertThat(expire("2027-03-01").body()).contains("\"members\":0,\"points\":0");
        assertThat(service.get("/v1/reconciliation").body())
                .isEqualTo("{\"reconciled\":true,\"records\":5,\"posted\":4,\"ignored\":0,"
                        + "\"rejected\":1,\"batch_points\":0,\"taken_over_points\":0,"
                        + "\"expiry_points\":-100,\"ledger_points\":-100,\"balance_points\":-100}");
    }

    @Test
    void anExpiryIsAnnounced() throws IOException {
        service.batch("k", EARN_100);
        expire("2027-01-31");
        assertThat(service.post("/v1/outbox/publish", null, "").body())
                .isEqualTo("{\"published\":2}");
        assertThat(Files.readString(service.broker.resolve("loyalty.points-expired.v1.ndjson")))
                .isEqualTo("{\"event_type\":\"loyalty.points-expired\",\"schema_version\":1,"
                        + "\"event_id\":\"expired-2027-01-MC-000001\",\"month\":\"2027-01\","
                        + "\"member_id\":\"MC-000001\",\"points\":-100}\n");
    }

    @Test
    void noExpiryWhileAnEventTimeIsMissing() throws Exception {
        service.batch("k", EARN_100);
        // An earlier release writes entries like this one.
        service.database.execute("""
                WITH t AS (INSERT INTO transactions (txn_id, type, member_id, amount, currency,
                    points, event_time, reverses_txn_id, status) VALUES ('OLD', 'EARN',
                    'MC-000002', '10', 'USD', '', '2027-01-01T00:00:00Z', '', 'posted') RETURNING id)
                INSERT INTO ledger_entries (transaction_id, member_id, entry_type, points)
                SELECT id, 'MC-000002', 'EARN', 15 FROM t""");
        assertRefused(expire("2027-01-31"), 409, "EVENT_TIME_MISSING");
        assertThat(service.database.number("SELECT count(*) FROM expiry_runs")).isZero();
        assertThat(service.database.number("SELECT count(*) FROM ledger_entries")).isEqualTo(2);
        // The way out: the state file has every event time.
        String state = service.get("/v1/state").body();
        try (RunningService other = new RunningService("")) {
            assertThat(other.post("/v1/state", null, state).status()).isEqualTo(201);
            assertThat(other.post("/v1/expiry-runs/2027-01-31", null, "").body())
                    .contains("\"members\":1,\"points\":-100");
        }
    }

    @Test
    void aStateMovesThereAndBack() throws IOException {
        service.post("/v1/batches", "b", Files.readString(
                RunningService.CONTRACT.resolve("batch_120.csv")));
        service.batch("old", EARN_100, REDEEM_30.replace("MC-000001", "MC-000003"));
        expire("2029-01-20");
        String state = service.get("/v1/state").body();
        assertThat(state).startsWith("circle-state,1\nT,A,EARN,MC-000001,100.00,USD,," + OLD
                + ",,posted,100\n").contains("\nR,2029-01,2029-01-20\nE,2029-01,MC-000001,-");
        try (RunningService other = new RunningService("")) {
            Reply reply = other.post("/v1/state", null, state);
            assertThat(reply.status()).isEqualTo(201);
            // 120 records less 8 repeats and 5 conflicts, and the 2 of the second batch.
            assertThat(reply.body()).isEqualTo("{\"transactions\":109,\"members\":12}");
            for (String path : List.of("/v1/state", "/v1/balances", "/v1/expiry-runs/2029-01")) {
                assertThat(other.get(path).body()).as(path).isEqualTo(service.get(path).body());
            }
            assertThat(other.get("/v1/reconciliation").body())
                    .startsWith("{\"reconciled\":true,\"records\":0,");
            assertThat(other.post("/v1/outbox/publish", null, "").body())
                    .isEqualTo("{\"published\":0}");
            assertThat(other.database.text("SELECT string_agg(DISTINCT origin, ',')"
                    + " FROM ledger_entries")).isEqualTo("legacy");
            // The next batch goes on in the same way in both places.
            for (RunningService one : List.of(service, other)) {
                one.batch("next", EARN_100, "N,REVERSE,MC-000001,,,," + OLD + ",A",
                        "O,REVERSE,MC-000004,,,," + OLD + ",T-00035");
            }
            assertThat(other.files("next")).isEqualTo(service.files("next"));
            assertThat(other.get("/v1/state").body()).isEqualTo(service.get("/v1/state").body());
            assertRefused(other.post("/v1/state", null, state), 409, "ALREADY_HERE");
        }
    }

    @Test
    void aStateThatOverlapsIsRefused() {
        service.batch("k", EARN_100, "X,EARN,MC-000002,0,USD,," + OLD + ",");
        String before = service.get("/v1/state").body();
        assertRefused(takeOver("circle-state,1\nT,N,EARN,MC-000001,5.00,USD,," + OLD
                + ",,posted,5\nEND,2\n"), 409, "ALREADY_HERE");
        assertRefused(takeOver("circle-state,1\nT,X,EARN,,,,,,,rejected,0\n"
                + "R,2027-01,2027-01-31\nEND,3\n"), 409, "ALREADY_HERE");
        assertRefused(takeOver("circle-state,1\nEND,2\n"), 422, "BAD_STATE");
        assertRefused(takeOver(""), 422, "BAD_STATE");
        assertRefused(service.post("/v1/state", null, new byte[5 * 1024 * 1024 + 1]), 413,
                "TOO_LARGE");
        assertThat(service.get("/v1/state").body()).isEqualTo(before);
        // A member with only a rejected record here never had points here.
        assertThat(takeOver("circle-state,1\nT,N,EARN,MC-000002,5.00,USD,," + OLD
                + ",,posted,8\nEND,2\n").status()).isEqualTo(201);
        assertThat(service.get("/v1/balances").body())
                .isEqualTo("member_id,points\nMC-000001,100\nMC-000002,8\n");
    }

    @Test
    void anEmptyStateIsAFile() {
        assertThat(service.get("/v1/state").body()).isEqualTo("circle-state,1\nEND,1\n");
        assertThat(takeOver("circle-state,1\nEND,1\n").body())
                .isEqualTo("{\"transactions\":0,\"members\":0}");
    }

    @Test
    void healthShowsTheNewestSchema() {
        assertThat(service.get("/v1/health").body()).contains("\"schema_version\":4");
    }
}
