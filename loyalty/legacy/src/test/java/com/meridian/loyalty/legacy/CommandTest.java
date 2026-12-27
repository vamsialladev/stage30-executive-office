package com.meridian.loyalty.legacy;

import static com.meridian.loyalty.legacy.Workbench.TIME;
import static com.meridian.loyalty.legacy.Workbench.earn;
import static com.meridian.loyalty.legacy.Workbench.memberAnswer;
import static com.meridian.loyalty.legacy.Workbench.redeem;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import org.w3c.dom.Element;

/** The command as a whole: files, exit codes and the MOCK directory. */
public class CommandTest {
    private static final String GOOD_BATCH = TxnRecord.HEADER + "\n" + earn("A", 1, "10") + "\n";
    private static final String GOOD_STATE = "circle-state,1\nEND,1\n";

    @Rule
    public final TemporaryFolder folder = new TemporaryFolder();

    private Workbench bench;
    private Path memberFile;

    @Before
    public void setUp() throws Exception {
        bench = new Workbench(folder.getRoot().toPath());
        memberFile = bench.directory.resolve("MC-000001.xml");
        Workbench.write(bench.batch, GOOD_BATCH);
        Workbench.write(bench.state, GOOD_STATE);
    }

    // Outputs

    @Test
    public void allOutputsToTheByte() throws Exception {
        bench.batch(earn("A", 2, "101.00"), "broken", earn("A", 2, "101.00"),
                redeem("B", 2, "2"), earn("C", 1, "x"));
        bench.assertOutput("postings.csv", "line,txn_id,member_id,type,points",
                "1,A,MC-000002,EARN,152", "4,B,MC-000002,REDEEM,-2");
        bench.assertOutput("rejected.csv", "line,txn_id,reason", "2,,MALFORMED", "5,C,BAD_AMOUNT");
        bench.assertOutput("ignored.csv", "line,txn_id", "3,A");
        bench.assertOutput("balances.csv", "member_id,points", "MC-000002,150");
        bench.assertOutput("summary.json", "{\"records\":5,\"posted\":2,\"ignored\":1,"
                + "\"rejected\":2,\"points_before\":0,\"points_posted\":150,\"points_after\":150}");
        assertEquals(Workbench.BATCH_FILES.length, countFiles(bench.out));
    }

    @Test
    public void expiryWritesItsTwoFilesOnly() throws Exception {
        bench.expire("2027-01-31");
        assertEquals(Workbench.EXPIRY_FILES.length, countFiles(bench.out));
    }

    @Test
    public void balancesAreByMemberAndLinesAreInNumberOrder() throws Exception {
        String[] records = new String[11];
        for (int i = 0; i < records.length; i++) {
            records[i] = earn("Z" + (99 - i), 6 - i % 6, "1");
        }
        bench.batch(records);
        bench.assertBalances("MC-000001,1", "MC-000002,4", "MC-000003,4", "MC-000004,2",
                "MC-000005,4", "MC-000006,4");
        String[] postings = Workbench.read(bench.out.resolve("postings.csv")).split("\n");
        for (int i = 1; i < postings.length; i++) {
            assertTrue(postings[i].startsWith(i + ","));
        }
    }

    @Test
    public void headerAloneIsZeroRecords() throws Exception {
        for (String text : new String[] {TxnRecord.HEADER, TxnRecord.HEADER + "\n"}) {
            Workbench.write(bench.batch, text);
            assertEquals(0, bench.runBatchFile());
            bench.assertOutput("summary.json", "{\"records\":0,\"posted\":0,\"ignored\":0,"
                    + "\"rejected\":0,\"points_before\":0,\"points_posted\":0,\"points_after\":0}");
            bench.assertPostings();
        }
    }

    @Test
    public void lastLineFeedMayBeLeftOut() throws Exception {
        Workbench.write(bench.batch, TxnRecord.HEADER + "\n" + earn("A", 1, "10"));
        assertEquals(0, bench.runBatchFile());
        bench.assertPostings("1,A,MC-000001,EARN,10");
    }

    @Test
    public void onlyLineFeedAndCommaSeparate() throws Exception {
        bench.batch(earn("\"a\u2028b\u0085;", 1, "1"), "");
        bench.assertPostings("1,\"a\u2028b\u0085;,MC-000001,EARN,1");
        bench.assertRejected("2,,MALFORMED");
    }

    @Test
    public void newFoldersAreMade() throws Exception {
        Path state = bench.root.resolve("new/deep/state.csv");
        Path out = bench.root.resolve("made/out");
        assertEquals(0, bench.run("batch", bench.batch.toString(), bench.directory.toString(),
                state.toString(), out.toString()));
        assertTrue(Files.exists(state));
        assertEquals(Workbench.BATCH_FILES.length, countFiles(out));
    }

    // Exit code 2

    @Test
    public void badFiles() throws Exception {
        String record = earn("A", 1, "10") + "\n";
        String[] bad = {"", "\n", "\n" + GOOD_BATCH, "\ufeff" + GOOD_BATCH,
            TxnRecord.HEADER.toUpperCase(java.util.Locale.ROOT) + "\n" + record,
            TxnRecord.HEADER + ",x\n" + record, TxnRecord.HEADER + " \n" + record,
            record, GOOD_BATCH.replace("\n", "\r\n"), GOOD_BATCH + "a\rb\n", GOOD_BATCH + "\0"};
        for (String text : bad) {
            Workbench.write(bench.batch, text);
            bench.assertBatchRefused(Refusal.BAD_FILE);
        }
    }

    @Test
    public void invalidUtf8IsABadFile() throws Exception {
        byte[][] endings = {{(byte) 0xff}, {(byte) 0xc3}, {(byte) 0xc0, (byte) 0x80},
            {(byte) 0xed, (byte) 0xa0, (byte) 0x80}};
        byte[] good = GOOD_BATCH.getBytes(StandardCharsets.UTF_8);
        for (byte[] ending : endings) {
            byte[] bytes = java.util.Arrays.copyOf(good, good.length + ending.length);
            System.arraycopy(ending, 0, bytes, good.length, ending.length);
            Files.write(bench.batch, bytes);
            bench.assertBatchRefused(Refusal.BAD_FILE);
        }
    }

    @Test
    public void missingBatchFileIsABadFile() throws Exception {
        Files.delete(bench.batch);
        bench.assertBatchRefused(Refusal.BAD_FILE);
    }

    // Exit code 3

    @Test
    public void missingFolderOrNotFoundAnswer() throws Exception {
        bench.assertRefused(Refusal.DIRECTORY_UNAVAILABLE, "batch", bench.batch.toString(),
                bench.root.resolve("none").toString(), bench.state.toString(),
                bench.out.toString());
        Files.delete(bench.directory.resolve("NOT_FOUND.xml"));
        bench.assertBatchRefused(Refusal.DIRECTORY_UNAVAILABLE);
    }

    @Test
    public void answersThatCannotBeUsed() throws Exception {
        String good = memberAnswer("MC-000001", "LEVEL_1");
        String[] bad = {"", "text", good.substring(0, good.length() - 5),
            memberAnswer("MC-000002", "LEVEL_1"), memberAnswer("MC-000001", "LEVEL_4"),
            memberAnswer("MC-000001", ""), memberAnswer("MC-000001", " LEVEL_1"),
            good.replace("member-directory:v1", "member-directory:v2"),
            good.replace("schemas.xmlsoap.org", "schemas.other"),
            Workbench.envelope(""), Workbench.fault("BUSY"),
            good.replace("<m:level>LEVEL_1</m:level>", ""),
            good.replace("<m:level>", "<m:level>LEVEL_2</m:level><m:level>")};
        for (String answer : bad) {
            Workbench.write(memberFile, answer);
            bench.assertBatchRefused(Refusal.DIRECTORY_UNAVAILABLE);
        }
        Workbench.write(memberFile, good);
        assertEquals(0, bench.runBatchFile());
    }

    @Test
    public void unreadableAnswerRefusesRecordsBeforeItToo() throws Exception {
        Workbench.write(bench.batch, GOOD_BATCH + earn("B", 2, "10") + "\n");
        Workbench.write(bench.directory.resolve("MC-000002.xml"), "broken");
        bench.assertBatchRefused(Refusal.DIRECTORY_UNAVAILABLE);
    }

    @Test
    public void documentTypesAndOutsideEntitiesAreRefused() throws Exception {
        Path secret = bench.root.resolve("outside.txt");
        Workbench.write(secret, "LEVEL_1");
        String good = memberAnswer("MC-000001", "LEVEL_1");
        String[] bad = {
            "<!DOCTYPE x>" + good,
            "<!DOCTYPE x [<!ENTITY e \"LEVEL_1\">]>" + memberAnswer("MC-000001", "&e;"),
            "<!DOCTYPE x [<!ENTITY e SYSTEM \"" + secret.toUri() + "\">]>"
                    + memberAnswer("MC-000001", "&e;"),
            "<!DOCTYPE x SYSTEM \"" + secret.toUri() + "\">" + good,
            memberAnswer("MC-000001", "&e;")};
        for (String answer : bad) {
            Workbench.write(memberFile, answer);
            bench.assertBatchRefused(Refusal.DIRECTORY_UNAVAILABLE);
        }
    }

    @Test
    public void onlyMembersThatReachTheCheckAreAskedFor() throws Exception {
        Workbench.write(memberFile, "broken");
        bench.batch(Workbench.earnAt("A", 1, "10", "never"), "B,OTHER,MC-000001,,,," + TIME + ",");
        bench.assertRejected("1,A,BAD_TIME", "2,B,UNKNOWN_TYPE");
    }

    @Test
    public void theRequestIsASoapMessage() throws Exception {
        byte[] request = SoapMessages.memberRequest("MC-000001");
        Element body = SoapMessages.body(request);
        assertEquals("MC-000001", SoapMessages.value(body, "memberId"));
    }

    // Exit code 4

    @Test
    public void wrongArguments() throws Exception {
        String b = bench.batch.toString();
        String d = bench.directory.toString();
        String s = bench.state.toString();
        String o = bench.out.toString();
        String[][] wrong = {{}, {"batch"}, {"batch", b, d, s}, {"batch", b, d, s, o, "x"},
            {"BATCH", b, d, s, o}, {"expire", "2027-01-31", s}, {"expire", "2027-01-31", s, o, "x"},
            {"expire", b, d, s, o}, {"other", "2027-01-31", s, o}, {"batch", b, d, s, ""}};
        for (String[] args : wrong) {
            bench.assertRefused(Refusal.USAGE, args);
        }
    }

    @Test
    public void datesThatDoNotExist() throws Exception {
        String[] wrong = {"2027-02-30", "2027-02-29", "2027-13-01", "2027-00-10", "0000-01-01",
            "2027-1-31", "20270131", "2027-01", "", "2027-01-31T00:00:00Z", " 2027-01-31"};
        for (String date : wrong) {
            bench.assertRefused(Refusal.USAGE, "expire", date, bench.state.toString(),
                    bench.out.toString());
        }
    }

    @Test
    public void outputFolderThatIsAFile() throws Exception {
        assertEquals(4, bench.run("batch", bench.batch.toString(), bench.directory.toString(),
                bench.state.toString(), bench.batch.toString()));
        assertEquals("USAGE\n", bench.errorText);
        assertEquals(GOOD_BATCH, Workbench.read(bench.batch));
        assertEquals(GOOD_STATE, Workbench.read(bench.state));
    }

    // Exit code 1 and the order of writing

    @Test
    public void failedWriteLeavesNoOutputAndTheOldState() throws Exception {
        Files.createDirectories(bench.out.resolve("summary.json"));
        assertEquals(1, bench.runBatchFile());
        assertEquals("IO_ERROR\n", bench.errorText);
        assertEquals("only the folder that was there", 1, countFiles(bench.out));
        assertEquals(GOOD_STATE, Workbench.read(bench.state));
        assertFalse(Files.exists(bench.root.resolve("state.csv.tmp")));
    }

    @Test
    public void sameInputGivesTheSameBytes() throws Exception {
        bench.batch(earn("B", 1, "10"), earn("A", 2, "10"));
        String state = Workbench.read(bench.state);
        String postings = Workbench.read(bench.out.resolve("postings.csv"));
        Workbench.write(bench.state, GOOD_STATE);
        assertEquals(0, bench.runBatchFile());
        assertEquals(state, Workbench.read(bench.state));
        assertEquals(postings, Workbench.read(bench.out.resolve("postings.csv")));
    }

    private static int countFiles(Path directory) throws Exception {
        int count = 0;
        try (DirectoryStream<Path> files = Files.newDirectoryStream(directory)) {
            for (Path file : files) {
                assertFalse(file.toString().endsWith(".tmp"));
                count++;
            }
        }
        return count;
    }
}
