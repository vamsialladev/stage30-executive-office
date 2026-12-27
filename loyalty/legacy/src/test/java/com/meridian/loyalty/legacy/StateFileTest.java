package com.meridian.loyalty.legacy;

import static com.meridian.loyalty.legacy.Workbench.TIME;
import static com.meridian.loyalty.legacy.Workbench.earn;
import static com.meridian.loyalty.legacy.Workbench.redeem;
import static com.meridian.loyalty.legacy.Workbench.reverse;
import static com.meridian.loyalty.legacy.Workbench.text;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public class StateFileTest {
    private static final String A = "T," + earn("A", 1, "10") + ",posted,10";
    private static final String B = "T," + earn("B", 1, "-1") + ",rejected,0";
    private static final String RUN = "R,2027-01,2027-01-31";
    private static final String ENTRY = "E,2027-01,MC-000001,-10";

    @Rule
    public final TemporaryFolder folder = new TemporaryFolder();

    private Workbench bench;

    @Before
    public void setUp() throws Exception {
        bench = new Workbench(folder.getRoot().toPath());
    }

    private static Ledger parse(String text) throws RefusedException {
        return StateFile.parse(text.getBytes(StandardCharsets.UTF_8));
    }

    private static void assertRoundTrip(String text) throws RefusedException {
        assertEquals(text, StateFile.write(parse(text)));
    }

    private static void assertBad(String text) {
        assertBad(text, text.getBytes(StandardCharsets.UTF_8));
    }

    private static void assertBad(String name, byte[] bytes) {
        try {
            StateFile.parse(bytes);
        } catch (RefusedException e) {
            assertEquals(Refusal.BAD_STATE, e.refusal());
            return;
        }
        fail("accepted: " + name);
    }

    /** A state with these lines and a right first line and END. */
    private static String state(String... lines) {
        return "circle-state,1\n" + text(lines) + "END," + (lines.length + 1) + "\n";
    }

    @Test
    public void roundTrips() throws Exception {
        assertRoundTrip(state());
        assertRoundTrip(state(A, B, RUN, ENTRY));
        assertRoundTrip(state(RUN, "R,2027-02,2027-02-01"));
        // Rejected records keep whatever was in their fields.
        assertRoundTrip(state("T,\"q\" ,x,y,z,\u00e9,\u20ac, ,-,rejected,0"));
        // A posted purchase of 0 points, and a member with a negative balance.
        assertRoundTrip(state("T," + earn("A", 1, "0.01") + ",posted,0",
                "T," + redeem("B", 4, "5") + ",posted,-5"));
        // The kinds of line in the example of the contract.
        assertRoundTrip(text("circle-state,1",
                "T,T-00001,EARN,MC-000001,124.36,USD,,2027-01-04T09:00:00Z,,posted,124",
                "T,T-00004,EARN,MC-000005,-45.00,USD,,2027-01-04T09:21:00Z,,rejected,0",
                "R,2027-01,2027-01-31", "E,2027-01,MC-000001,-124", "END,5"));
    }

    @Test
    public void balanceIsTheSumOfPostingsAndExpiry() throws Exception {
        Ledger ledger = parse(state(A, "T," + earn("C", 1, "5") + ",posted,5", RUN, ENTRY));
        assertEquals(5, ledger.balanceOf("MC-000001"));
        assertEquals(5, ledger.sumOfBalances());
    }

    @Test
    public void wrongFrame() throws Exception {
        assertBad("");
        assertBad("\n");
        assertBad("circle-state,1\n");
        assertBad("END,0\n");
        assertBad("circle-state,2\nEND,1\n");
        assertBad("\ufeffcircle-state,1\nEND,1\n");
        assertBad("circle-state,1\n" + A + "\n");
        assertBad("circle-state,1\n" + A + "\nEND,1\n");
        assertBad("circle-state,1\n" + A + "\nEND,3\n");
        assertBad("circle-state,1\n" + A + "\nEND,02\n");
        assertBad("circle-state,1\n" + A + "\nEND,x\n");
        assertBad("circle-state,1\n" + A + "\nEND,2\n\n");
        assertBad("circle-state,1\n" + A + "\nEND,2\n" + B + "\n");
        assertBad("circle-state,1\n" + A + "\nEND,2");
        assertBad(state(A).replace("\n", "\r\n"));
        assertBad(state(A).replace("USD", "US\0"));
        byte[] notUtf8 = state(A).getBytes(StandardCharsets.UTF_8);
        notUtf8[20] = (byte) 0xff;
        assertBad("not UTF-8", notUtf8);
    }

    @Test
    public void unreadableLines() throws Exception {
        assertBad(state(""));
        assertBad(state("X,1"));
        assertBad(state("t" + A.substring(1)));
        assertBad(state(A + ","));
        assertBad(state("T," + earn("A", 1, "10") + ",posted"));
        assertBad(state("T," + earn("", 1, "10") + ",posted,10"));
        assertBad(state("T," + earn("A", 1, "10") + ",waiting,10"));
        assertBad(state("T," + earn("A", 1, "10") + ",rejected,10"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,1.0"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,+10"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,010"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,-0"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,-10"));
        assertBad(state("T," + earn("A", 1, "10") + ",posted,9999999999999999999999"));
        assertBad(state("T," + redeem("A", 1, "10") + ",posted,10"));
        assertBad(state("T,A,OTHER,MC-000001,10,USD,," + TIME + ",,posted,10"));
        assertBad(state("T,A,EARN,MC-1,10,USD,," + TIME + ",,posted,10"));
        assertBad(state("T,A,EARN,MC-000001,10,USD,,,,posted,10"));
        assertBad(state("R,2027-01"));
        assertBad(state("R,2027-01,2027-02-01"));
        assertBad(state("R,2027-02,2027-02-30"));
        assertBad(state(RUN, "E,2027-01,MC-000001,10"));
        assertBad(state(RUN, "E,2027-01,MC-000001,0"));
        assertBad(state(RUN, "E,2027-01,MC-1,-10"));
        assertBad(state(RUN, ENTRY + ","));
        assertBad(state(ENTRY));
    }

    @Test
    public void repeatedOrMisplacedLines() throws Exception {
        assertBad(state(A, A));
        assertBad(state(A, "T," + earn("A", 1, "11") + ",posted,11"));
        assertBad(state(B, A));
        assertBad(state(RUN, RUN));
        assertBad(state(RUN, A));
        assertBad(state(RUN, ENTRY, ENTRY));
        assertBad(state(RUN, ENTRY, "R,2027-02,2027-02-01"));
        assertBad(state("R,2027-02,2027-02-01", RUN));
    }

    @Test
    public void sumsThatDoNotFit() throws Exception {
        String[] lines = new String[12];
        for (int i = 0; i < lines.length; i++) {
            lines[i] = "T," + earn("A" + (char) ('a' + i), 1, "1") + ",posted,999999999999999999";
        }
        assertBad(state(lines));
    }

    @Test
    public void linesAreInTheOrderOfTheirBytes() throws Exception {
        // U+1F600 is above U+FF5E in UTF-8 but below it in String.compareTo.
        bench.batch(earn("\ud83d\ude00", 1, "1"), earn("\uff5e", 1, "2"), earn("a", 1, "3"),
                earn("B", 1, "4"), earn("a-", 1, "5"));
        assertEquals(state("T," + earn("B", 1, "4") + ",posted,4",
                "T," + earn("a", 1, "3") + ",posted,3",
                "T," + earn("a-", 1, "5") + ",posted,5",
                "T," + earn("\uff5e", 1, "2") + ",posted,2",
                "T," + earn("\ud83d\ude00", 1, "1") + ",posted,1"), Workbench.read(bench.state));
        assertRoundTrip(Workbench.read(bench.state));
    }

    @Test
    public void aSecondBatchContinuesFromTheState() throws Exception {
        bench.batch(earn("A", 1, "10"), reverse("R", 1, "LATE"), earn("B", 1, "-1"),
                earn("C", 1, "3"), reverse("RC", 1, "C"));
        bench.batch(earn("A", 1, "10"), earn("A", 1, "11"), earn("LATE", 1, "5"),
                reverse("R", 1, "LATE"), reverse("R2", 1, "A"), reverse("R3", 1, "C"),
                earn("B", 1, "-1"), reverse("R4", 1, "R"));
        bench.assertIgnored("1,A", "4,R", "7,B");
        bench.assertRejected("2,A,ID_CONFLICT", "6,R3,ALREADY_REVERSED", "8,R4,TARGET_NOT_POSTED");
        bench.assertPostings("3,LATE,MC-000001,EARN,5", "5,R2,MC-000001,REVERSE,-10");
        bench.assertBalances("MC-000001,5");
        bench.assertOutput("summary.json", "{\"records\":8,\"posted\":2,\"ignored\":3,"
                + "\"rejected\":3,\"points_before\":10,\"points_posted\":-5,\"points_after\":5}");
        assertRoundTrip(Workbench.read(bench.state));
    }

    @Test
    public void malformedAndConflictingRecordsAreNotInTheState() throws Exception {
        bench.batch("broken", earn("A", 1, "10"), earn("A", 1, "11"));
        assertEquals(state(A), Workbench.read(bench.state));
    }

    @Test
    public void damagedStateIsRefusedByBothCommands() throws Exception {
        Workbench.write(bench.batch, TxnRecord.HEADER + "\n");
        Workbench.write(bench.state, "circle-state,1\nEND,9\n");
        bench.assertBatchRefused(Refusal.BAD_STATE);
        bench.assertRefused(Refusal.BAD_STATE, "expire", "2027-01-31", bench.state.toString(),
                bench.out.toString());
    }

    @Test
    public void aFolderIsNotAState() throws Exception {
        Workbench.write(bench.batch, TxnRecord.HEADER + "\n");
        Files.createDirectory(bench.state);
        bench.assertBatchRefused(Refusal.BAD_STATE);
        assertTrue(Files.isDirectory(bench.state));
    }
}
