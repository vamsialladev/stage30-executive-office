package com.meridian.loyalty.legacy;

import static com.meridian.loyalty.legacy.Workbench.TIME;
import static com.meridian.loyalty.legacy.Workbench.earn;
import static com.meridian.loyalty.legacy.Workbench.redeem;
import static com.meridian.loyalty.legacy.Workbench.reverse;
import static org.junit.Assert.assertEquals;

import java.math.BigDecimal;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public class BatchRulesTest {
    @Rule
    public final TemporaryFolder folder = new TemporaryFolder();

    private Workbench bench;

    @Before
    public void setUp() throws Exception {
        bench = new Workbench(folder.getRoot().toPath());
    }

    // Rounding

    @Test
    public void tiesGoToTheEvenNumberAtLevel1() {
        assertPoints(100, Level.LEVEL_1, "100.50");
        assertPoints(102, Level.LEVEL_1, "101.50");
    }

    @Test
    public void tiesGoToTheEvenNumberAtLevel2() {
        assertPoints(154, Level.LEVEL_2, "103.00");
        assertPoints(152, Level.LEVEL_2, "101.00");
    }

    @Test
    public void tiesGoToTheEvenNumberAtLevel3() {
        assertPoints(200, Level.LEVEL_3, "100.25");
        assertPoints(202, Level.LEVEL_3, "100.75");
    }

    @Test
    public void nearTiesGoToTheNearestNumber() {
        assertPoints(100, Level.LEVEL_1, "100.49");
        assertPoints(101, Level.LEVEL_1, "100.51");
        assertPoints(154, Level.LEVEL_2, "102.99");
        assertPoints(155, Level.LEVEL_2, "103.01");
        assertPoints(1999999999L + 1, Level.LEVEL_3, "999999999.99");
    }

    private static void assertPoints(long expected, Level level, String amount) {
        assertEquals(expected, level.pointsFor(new BigDecimal(amount)));
    }

    @Test
    public void tinyPurchaseIsPostedWithZeroPoints() throws Exception {
        bench.batch(earn("A", 1, "0.5"), earn("B", 1, "0.01"));
        bench.assertPostings("1,A,MC-000001,EARN,0", "2,B,MC-000001,EARN,0");
        bench.assertBalances("MC-000001,0");
    }

    // One check at a time

    @Test
    public void malformedLines() throws Exception {
        bench.batch("", "A,EARN", earn("B", 1, "5") + ",", earn("", 1, "5"));
        bench.assertRejected("1,,MALFORMED", "2,,MALFORMED", "3,,MALFORMED", "4,,MALFORMED");
    }

    @Test
    public void malformedLineOwnsNoId() throws Exception {
        bench.batch("A,EARN", earn("A", 1, "5"));
        bench.assertRejected("1,,MALFORMED");
        bench.assertPostings("2,A,MC-000001,EARN,5");
    }

    @Test
    public void unknownTypes() throws Exception {
        bench.batch("A,TRANSFER,MC-000001,,,," + TIME + ",", "B,earn,MC-000001,5,USD,," + TIME + ",",
                "C,,MC-000001,5,USD,," + TIME + ",", "D, EARN,MC-000001,5,USD,," + TIME + ",");
        bench.assertRejected("1,A,UNKNOWN_TYPE", "2,B,UNKNOWN_TYPE", "3,C,UNKNOWN_TYPE",
                "4,D,UNKNOWN_TYPE");
    }

    @Test
    public void badTimes() throws Exception {
        String[] bad = {"", "2027-02-30T10:00:00Z", "2027-02-29T10:00:00Z", "2027-13-01T10:00:00Z",
            "2027-01-00T10:00:00Z", "0000-01-01T10:00:00Z", "2027-01-04T24:00:00Z",
            "2027-01-04T10:60:00Z", "2027-01-04T10:00:60Z", "2027-01-04T10:00:00", "2027-01-04",
            "2027-01-04t10:00:00z", "2027-01-04T10:00:00.0Z", "2027-01-04T10:00:00+00:00",
            " 2027-01-04T10:00:00Z", "2027-01-04T10:00:00Z ",
            "\u0662\u0660\u0662\u0667-01-04T10:00:00Z"};
        String[] records = new String[bad.length];
        String[] expected = new String[bad.length];
        for (int i = 0; i < bad.length; i++) {
            records[i] = Workbench.earnAt("T" + i, 1, "5.00", bad[i]);
            expected[i] = (i + 1) + ",T" + i + ",BAD_TIME";
        }
        bench.batch(records);
        bench.assertRejected(expected);
    }

    @Test
    public void edgesOfGoodTimes() throws Exception {
        bench.batch(Workbench.earnAt("A", 1, "1", "0001-01-01T00:00:00Z"),
                Workbench.earnAt("B", 1, "1", "9999-12-31T23:59:59Z"),
                Workbench.earnAt("C", 1, "1", "2028-02-29T10:00:00Z"));
        bench.assertRejected();
    }

    @Test
    public void missingAndUnknownMembers() throws Exception {
        bench.batch("A,EARN,,5,USD,," + TIME + ",", "B,EARN,MC-900001,5,USD,," + TIME + ",",
                "C,EARN,MC-1,5,USD,," + TIME + ",", "D,EARN,mc-000001,5,USD,," + TIME + ",",
                "E,EARN,../MC-000001,5,USD,," + TIME + ",", "F,EARN, ,5,USD,," + TIME + ",",
                "G,REVERSE,MC-900001,,,," + TIME + ",A");
        bench.assertRejected("1,A,MISSING_MEMBER", "2,B,UNKNOWN_MEMBER", "3,C,UNKNOWN_MEMBER",
                "4,D,UNKNOWN_MEMBER", "5,E,UNKNOWN_MEMBER", "6,F,UNKNOWN_MEMBER",
                "7,G,UNKNOWN_MEMBER");
    }

    @Test
    public void onlyUsDollarsEarn() throws Exception {
        bench.batch("A,EARN,MC-000001,5,EUR,," + TIME + ",", "B,EARN,MC-000001,5,,," + TIME + ",",
                "C,EARN,MC-000001,5,usd,," + TIME + ",");
        bench.assertRejected("1,A,UNSUPPORTED_CURRENCY", "2,B,UNSUPPORTED_CURRENCY",
                "3,C,UNSUPPORTED_CURRENCY");
    }

    @Test
    public void badAmounts() throws Exception {
        String[] bad = {"", "+5", ".5", "5.", "1e3", "12.5O", "10.005", "--5", " 5", "5 ", "-",
            "1234567890", "\u0665", "0x10"};
        String[] records = new String[bad.length];
        String[] expected = new String[bad.length];
        for (int i = 0; i < bad.length; i++) {
            records[i] = earn("T" + i, 1, bad[i]);
            expected[i] = (i + 1) + ",T" + i + ",BAD_AMOUNT";
        }
        bench.batch(records);
        bench.assertRejected(expected);
    }

    @Test
    public void amountsMustBeAboveZero() throws Exception {
        bench.batch(earn("A", 1, "0"), earn("B", 1, "0.00"), earn("C", 1, "-45.00"),
                earn("D", 1, "-0"), earn("E", 1, "000000005.0"));
        bench.assertRejected("1,A,NOT_POSITIVE", "2,B,NOT_POSITIVE", "3,C,NOT_POSITIVE",
                "4,D,NOT_POSITIVE");
        bench.assertPostings("5,E,MC-000001,EARN,5");
    }

    @Test
    public void pointsOfARedemption() throws Exception {
        bench.batch(earn("X", 1, "100"), redeem("A", 1, ""), redeem("B", 1, "5."),
                redeem("C", 1, ".5"), redeem("D", 1, "+5"), redeem("E", 1, "1234567890"),
                redeem("F", 1, "5.0"), redeem("G", 1, "0.25"), redeem("H", 1, "-1.5"),
                redeem("I", 1, "5.00000000000000000000"), redeem("J", 1, "0"),
                redeem("K", 1, "-5"), redeem("L", 1, "007"));
        bench.assertRejected("2,A,BAD_AMOUNT", "3,B,BAD_AMOUNT", "4,C,BAD_AMOUNT",
                "5,D,BAD_AMOUNT", "6,E,BAD_AMOUNT", "7,F,FRACTIONAL_POINTS",
                "8,G,FRACTIONAL_POINTS", "9,H,FRACTIONAL_POINTS", "10,I,FRACTIONAL_POINTS",
                "11,J,NOT_POSITIVE", "12,K,NOT_POSITIVE");
        bench.assertPostings("1,X,MC-000001,EARN,100", "13,L,MC-000001,REDEEM,-7");
    }

    @Test
    public void filledFieldsThatShouldBeEmptyAreNotRefused() throws Exception {
        bench.batch("A,EARN,MC-000001,5.00,USD,x," + TIME + ",y",
                "B,REDEEM,MC-000001,z,EUR,5," + TIME + ",A",
                "C,REVERSE,MC-000001,1,2,3," + TIME + ",B");
        bench.assertPostings("1,A,MC-000001,EARN,5", "2,B,MC-000001,REDEEM,-5",
                "3,C,MC-000001,REVERSE,5");
    }

    // Balance

    @Test
    public void redemptionMayTakeTheWholeBalanceButNotMore() throws Exception {
        bench.batch(earn("A", 1, "100"), redeem("B", 1, "101"), redeem("C", 1, "100"),
                redeem("D", 1, "1"), earn("E", 1, "1"));
        bench.assertRejected("2,B,INSUFFICIENT_BALANCE", "4,D,INSUFFICIENT_BALANCE");
        bench.assertPostings("1,A,MC-000001,EARN,100", "3,C,MC-000001,REDEEM,-100",
                "5,E,MC-000001,EARN,1");
    }

    @Test
    public void reversalMayMakeTheBalanceNegativeAndRedemptionsWait() throws Exception {
        bench.batch(earn("A", 1, "100"), redeem("B", 1, "80"), reverse("C", 1, "A"),
                redeem("D", 1, "1"), earn("E", 1, "80"), redeem("F", 1, "1"),
                earn("G", 1, "1"), redeem("H", 1, "1"));
        bench.assertRejected("4,D,INSUFFICIENT_BALANCE", "6,F,INSUFFICIENT_BALANCE");
        bench.assertBalances("MC-000001,0");
    }

    @Test
    public void negativeBalanceIsListed() throws Exception {
        bench.batch(earn("A", 1, "100"), redeem("B", 1, "80"), reverse("C", 1, "A"));
        bench.assertBalances("MC-000001,-80");
    }

    // Repeats

    @Test
    public void identicalRepeatIsIgnoredAlsoOfARejectedRecord() throws Exception {
        bench.batch(earn("A", 1, "10"), earn("A", 1, "10"), earn("B", 1, "-1"),
                earn("B", 1, "-1"));
        bench.assertIgnored("2,A", "4,B");
        bench.assertRejected("3,B,NOT_POSITIVE");
        bench.assertPostings("1,A,MC-000001,EARN,10");
    }

    @Test
    public void changedRepeatIsAConflictAndTheFirstStands() throws Exception {
        bench.batch(earn("A", 1, "10"), earn("A", 1, "10.0"), earn("A", 1, "10") + "x",
                earn("B", 1, "-1"), earn("B", 1, "1"), earn("A", 1, "10"));
        bench.assertRejected("2,A,ID_CONFLICT", "3,A,ID_CONFLICT", "4,B,NOT_POSITIVE",
                "5,B,ID_CONFLICT");
        bench.assertIgnored("6,A");
        bench.assertBalances("MC-000001,10");
    }

    @Test
    public void repeatOfAWaitingReversal() throws Exception {
        bench.batch(reverse("R", 1, "A"), reverse("R", 1, "A"), reverse("R", 1, "B"),
                earn("A", 1, "10"));
        bench.assertIgnored("2,R");
        bench.assertRejected("3,R,ID_CONFLICT");
        bench.assertPostings("1,R,MC-000001,REVERSE,-10", "4,A,MC-000001,EARN,10");
    }

    // Reversals

    @Test
    public void reversalPostsTheExactOpposite() throws Exception {
        bench.batch(earn("A", 2, "101.00"), redeem("B", 2, "52"), reverse("C", 2, "B"),
                reverse("D", 2, "A"));
        bench.assertPostings("1,A,MC-000002,EARN,152", "2,B,MC-000002,REDEEM,-52",
                "3,C,MC-000002,REVERSE,52", "4,D,MC-000002,REVERSE,-152");
        bench.assertBalances("MC-000002,0");
    }

    @Test
    public void earlyReversalIsPostedAfterTheLastRecordAndListedAtItsLine() throws Exception {
        bench.batch(reverse("R", 1, "A"), earn("A", 1, "10"), redeem("B", 1, "10"));
        bench.assertPostings("1,R,MC-000001,REVERSE,-10", "2,A,MC-000001,EARN,10",
                "3,B,MC-000001,REDEEM,-10");
        bench.assertBalances("MC-000001,-10");
    }

    @Test
    public void secondReversalOfATarget() throws Exception {
        bench.batch(earn("A", 1, "10"), reverse("R1", 1, "A"), reverse("R2", 1, "A"));
        bench.assertRejected("3,R2,ALREADY_REVERSED");
    }

    @Test
    public void ofTwoWaitingReversalsTheFirstInTheFileWins() throws Exception {
        bench.batch(reverse("R2", 1, "A"), reverse("R1", 1, "A"), earn("A", 1, "10"));
        bench.assertPostings("1,R2,MC-000001,REVERSE,-10", "3,A,MC-000001,EARN,10");
        bench.assertRejected("2,R1,ALREADY_REVERSED");
    }

    @Test
    public void aLaterReversalBeatsAWaitingOne() throws Exception {
        bench.batch(reverse("R1", 1, "A"), earn("A", 1, "10"), reverse("R2", 1, "A"));
        bench.assertPostings("2,A,MC-000001,EARN,10", "3,R2,MC-000001,REVERSE,-10");
        bench.assertRejected("1,R1,ALREADY_REVERSED");
    }

    @Test
    public void reversalChains() throws Exception {
        bench.batch(earn("A", 1, "10"), reverse("R1", 1, "A"), reverse("R2", 1, "R1"),
                reverse("R3", 1, "R2"));
        bench.assertRejected("3,R2,REVERSAL_OF_REVERSAL", "4,R3,TARGET_NOT_POSTED");
    }

    @Test
    public void reversalOfAWaitingReversalIsNotPosted() throws Exception {
        bench.batch(reverse("R1", 1, "A"), reverse("R2", 1, "R1"), earn("A", 1, "10"));
        bench.assertRejected("2,R2,TARGET_NOT_POSTED");
        bench.assertPostings("1,R1,MC-000001,REVERSE,-10", "3,A,MC-000001,EARN,10");
    }

    @Test
    public void waitingChainSeesWhatTheOneBeforeDid() throws Exception {
        // On the second try R1 finds R2 seen but still waiting. Then R2 is posted.
        bench.batch(reverse("R1", 1, "R2"), reverse("R2", 1, "A"), earn("A", 1, "10"));
        bench.assertRejected("1,R1,TARGET_NOT_POSTED");
        bench.assertPostings("2,R2,MC-000001,REVERSE,-10", "3,A,MC-000001,EARN,10");
    }

    @Test
    public void waitingReversalFindsAPostedReversal() throws Exception {
        bench.batch(earn("A", 1, "10"), reverse("R1", 1, "R2"), reverse("R2", 1, "A"));
        bench.assertRejected("2,R1,REVERSAL_OF_REVERSAL");
    }

    @Test
    public void reversalsWithoutAUsableTarget() throws Exception {
        bench.batch(reverse("R1", 1, ""), reverse("R2", 1, "R2"), reverse("R3", 1, "Z"),
                earn("B", 1, "-1"), reverse("R4", 1, "B"));
        bench.assertRejected("1,R1,ORPHAN_REVERSAL", "2,R2,TARGET_NOT_POSTED",
                "3,R3,ORPHAN_REVERSAL", "4,B,NOT_POSITIVE", "5,R4,TARGET_NOT_POSTED");
    }

    @Test
    public void reversalForAnotherMemberDoesNotUseUpTheTarget() throws Exception {
        bench.batch(earn("A", 1, "10"), reverse("R1", 2, "A"), reverse("R2", 1, "A"));
        bench.assertRejected("2,R1,MEMBER_MISMATCH");
        bench.assertPostings("1,A,MC-000001,EARN,10", "3,R2,MC-000001,REVERSE,-10");
    }

    // Order of checks: each record fails two checks, and the earlier one is the reason

    @Test
    public void theFirstFailedCheckIsTheReason() throws Exception {
        String badTime = "2027-02-30T10:00:00Z";
        bench.batch(
                earn("OLD", 1, "10"),
                "OLD,TRANSFER,MC-000001,10,USD,," + TIME + ",",
                "C04,TRANSFER,MC-000001,10,USD,," + badTime + ",",
                "C05,EARN,,10,USD,," + badTime + ",",
                "C06,EARN,,10,EUR,," + TIME + ",",
                "C07,EARN,MC-900001,10,EUR,," + TIME + ",",
                "C08,EARN,MC-000001,abc,EUR,," + TIME + ",",
                "C09,EARN,MC-000001,-1.005,USD,," + TIME + ",",
                redeem("C10", 1, "-1.5"),
                redeem("C11", 5, "0"),
                "C12,REVERSE,MC-900001,,,," + TIME + ",NOWHERE",
                reverse("REV", 1, "OLD"),
                reverse("C14", 2, "REV"),
                reverse("C15", 2, "OLD"),
                reverse("C16", 2, "C15"));
        bench.assertRejected("2,OLD,ID_CONFLICT", "3,C04,UNKNOWN_TYPE", "4,C05,BAD_TIME",
                "5,C06,MISSING_MEMBER", "6,C07,UNKNOWN_MEMBER", "7,C08,UNSUPPORTED_CURRENCY",
                "8,C09,BAD_AMOUNT", "9,C10,FRACTIONAL_POINTS", "10,C11,NOT_POSITIVE",
                "11,C12,UNKNOWN_MEMBER", "13,C14,REVERSAL_OF_REVERSAL", "14,C15,ALREADY_REVERSED",
                "15,C16,TARGET_NOT_POSTED");
    }
}
