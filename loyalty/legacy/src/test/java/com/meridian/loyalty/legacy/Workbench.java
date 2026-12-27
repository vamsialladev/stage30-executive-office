package com.meridian.loyalty.legacy;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * A folder with a MOCK member directory, a state file and an output folder, and the command run
 * on them. Members 1, 4: Level 1. Members 2, 5: Level 2. Members 3, 6: Level 3. Synthetic data.
 */
final class Workbench {
    static final String TIME = "2027-01-04T09:00:00Z";
    static final String[] BATCH_FILES =
            {"postings.csv", "rejected.csv", "ignored.csv", "balances.csv", "summary.json"};
    static final String[] EXPIRY_FILES = {"expiry.csv", "balances_after_expiry.csv"};

    final Path root;
    final Path directory;
    final Path state;
    final Path batch;
    final Path out;
    String errorText = "";

    Workbench(Path root) throws IOException {
        this.root = root;
        directory = root.resolve("directory");
        state = root.resolve("state.csv");
        batch = root.resolve("batch.csv");
        out = root.resolve("out");
        Files.createDirectory(directory);
        for (int i = 1; i <= 6; i++) {
            String member = "MC-00000" + i;
            write(directory.resolve(member + ".xml"),
                    memberAnswer(member, "LEVEL_" + ((i - 1) % 3 + 1)));
        }
        write(directory.resolve("NOT_FOUND.xml"), fault("MEMBER_NOT_FOUND"));
    }

    static String memberAnswer(String member, String level) {
        return envelope("<m:GetMemberResponse xmlns:m=\"urn:meridian:member-directory:v1\">"
                + "<m:memberId>" + member + "</m:memberId><m:level>" + level
                + "</m:level></m:GetMemberResponse>");
    }

    static String fault(String text) {
        return envelope("<soap:Fault><faultcode>soap:Client</faultcode><faultstring>" + text
                + "</faultstring></soap:Fault>");
    }

    static String envelope(String body) {
        return "<soap:Envelope xmlns:soap=\"http://schemas.xmlsoap.org/soap/envelope/\">"
                + "<soap:Body>" + body + "</soap:Body></soap:Envelope>";
    }

    static String earn(String id, int member, String amount) {
        return earnAt(id, member, amount, TIME);
    }

    static String earnAt(String id, int member, String amount, String time) {
        return id + ",EARN,MC-00000" + member + "," + amount + ",USD,," + time + ",";
    }

    static String redeem(String id, int member, String points) {
        return redeemAt(id, member, points, TIME);
    }

    static String redeemAt(String id, int member, String points, String time) {
        return id + ",REDEEM,MC-00000" + member + ",,," + points + "," + time + ",";
    }

    static String reverse(String id, int member, String target) {
        return id + ",REVERSE,MC-00000" + member + ",,,," + TIME + "," + target;
    }

    static String text(String... lines) {
        StringBuilder text = new StringBuilder();
        for (String line : lines) {
            text.append(line).append('\n');
        }
        return text.toString();
    }

    static void write(Path file, String text) throws IOException {
        Files.write(file, text.getBytes(StandardCharsets.UTF_8));
    }

    static String read(Path file) throws IOException {
        return new String(Files.readAllBytes(file), StandardCharsets.UTF_8);
    }

    int run(String... args) throws IOException {
        ByteArrayOutputStream err = new ByteArrayOutputStream();
        int code = Main.run(args, new PrintStream(err, true, "UTF-8"));
        errorText = err.toString("UTF-8");
        return code;
    }

    int runBatchFile() throws IOException {
        return run("batch", batch.toString(), directory.toString(), state.toString(),
                out.toString());
    }

    int runExpiry(String date) throws IOException {
        return run("expire", date, state.toString(), out.toString());
    }

    /** Runs a batch of these records, which must succeed. */
    void batch(String... records) throws IOException {
        write(batch, TxnRecord.HEADER + "\n" + text(records));
        assertEquals(errorText, 0, runBatchFile());
        assertEquals("", errorText);
    }

    void expire(String date) throws IOException {
        assertEquals(0, runExpiry(date));
        assertEquals("", errorText);
    }

    void assertOutput(String name, String... lines) throws IOException {
        assertEquals(text(lines), read(out.resolve(name)));
    }

    void assertRejected(String... rows) throws IOException {
        assertOutput("rejected.csv", withHeader("line,txn_id,reason", rows));
    }

    void assertPostings(String... rows) throws IOException {
        assertOutput("postings.csv", withHeader("line,txn_id,member_id,type,points", rows));
    }

    void assertIgnored(String... rows) throws IOException {
        assertOutput("ignored.csv", withHeader("line,txn_id", rows));
    }

    void assertBalances(String... rows) throws IOException {
        assertOutput("balances.csv", withHeader("member_id,points", rows));
    }

    void assertExpired(String... rows) throws IOException {
        assertOutput("expiry.csv", withHeader("member_id,points", rows));
    }

    void assertBalancesAfterExpiry(String... rows) throws IOException {
        assertOutput("balances_after_expiry.csv", withHeader("member_id,points", rows));
    }

    /** The run is refused with this code and text, writes nothing and leaves the state alone. */
    void assertRefused(Refusal refusal, String... args) throws IOException {
        byte[] before = Files.isRegularFile(state) ? Files.readAllBytes(state) : null;
        assertFalse(Files.exists(out));
        int code = run(args);
        assertEquals(refusal.exitCode(), code);
        assertEquals(refusal.name() + "\n", errorText);
        assertFalse("an output exists", Files.exists(out));
        if (before == null) {
            assertFalse("a state exists", Files.isRegularFile(state));
        } else {
            assertArrayEquals(before, Files.readAllBytes(state));
        }
        assertFalse(Files.exists(root.resolve("state.csv.tmp")));
    }

    void assertBatchRefused(Refusal refusal) throws IOException {
        assertRefused(refusal, "batch", batch.toString(), directory.toString(), state.toString(),
                out.toString());
    }

    private static String[] withHeader(String header, String[] rows) {
        String[] lines = new String[rows.length + 1];
        lines[0] = header;
        System.arraycopy(rows, 0, lines, 1, rows.length);
        return lines;
    }
}
