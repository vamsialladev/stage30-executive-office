package com.meridian.loyalty.modern.rules;

import static com.meridian.loyalty.modern.rules.RulesOnPaper.earn;
import static com.meridian.loyalty.modern.rules.RulesOnPaper.outcome;
import static com.meridian.loyalty.modern.rules.RulesOnPaper.redeem;
import static com.meridian.loyalty.modern.rules.RulesOnPaper.reverse;
import static com.meridian.loyalty.modern.rules.RulesOnPaper.run;
import static com.meridian.loyalty.modern.rules.RulesOnPaper.texts;
import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.rules.BatchOutcome.Posting;
import com.meridian.loyalty.modern.rules.BatchOutcome.Rejected;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

class BatchRulesTest {

    @ParameterizedTest
    @CsvSource({
            "MC-000001, 100.50, 100", "MC-000001, 101.50, 102",
            "MC-000002, 103.00, 154", "MC-000002, 101.00, 152",
            "MC-000003, 100.25, 200", "MC-000003, 100.75, 202",
            "MC-000001, 124.36, 124", "MC-000002, 0.33, 0", "MC-000002, 0.34, 1",
            "MC-000003, 999999999.99, 2000000000", "MC-000001, 0.01, 0", "MC-000001, 7, 7",
            "MC-000001, 007.5, 8"})
    void earningRoundsHalfToEven(String member, String amount, String points) {
        assertThat(run(earn("A", member, amount))).containsExactly("posted " + points);
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "A", "A,EARN,MC-000001,1.00,USD,,2027-01-04T09:00:00Z",
            "A,EARN,MC-000001,1.00,USD,,2027-01-04T09:00:00Z,,",
            ",EARN,MC-000001,1.00,USD,,2027-01-04T09:00:00Z,"})
    void aLineThatCannotBeReadIsMalformed(String line) {
        assertThat(outcome(Drills.none(), new KnownLedger(), line).rejected())
                .containsExactly(new Rejected(1, "", Reason.MALFORMED));
    }

    @Test
    void aMalformedLineOwnsNoId() {
        assertThat(run("A,EARN", earn("A", "MC-000001", "5"))).containsExactly("MALFORMED", "posted 5");
    }

    @ParameterizedTest
    @ValueSource(strings = {"TRANSFER", "earn", "", "EARN "})
    void unknownType(String type) {
        assertThat(run("A," + type + ",MC-000001,1.00,USD,,2027-01-04T09:00:00Z,"))
                .containsExactly("UNKNOWN_TYPE");
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "2027-02-30T10:00:00Z", "2026-02-29T10:00:00Z",
            "2027-01-04T24:00:00Z", "2027-01-04T23:60:00Z", "2027-01-04T23:59:60Z",
            "0000-01-01T00:00:00Z", "2027-13-01T00:00:00Z", "2027-01-04 09:00:00Z",
            "2027-01-04T09:00:00", "2027-01-04T09:00:00+00:00", "2027-01-04T09:00:00.0Z",
            "2027-01-04t09:00:00z", "2027-1-4T09:00:00Z", " 2027-01-04T09:00:00Z",
            "\u0662027-01-04T09:00:00Z"})
    void badTime(String time) {
        assertThat(run("A,EARN,MC-000001,1.00,USD,," + time + ",")).containsExactly("BAD_TIME");
    }

    @ParameterizedTest
    @ValueSource(strings = {"0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2024-02-29T00:00:00Z"})
    void goodTime(String time) {
        assertThat(run("A,EARN,MC-000001,1.00,USD,," + time + ",")).containsExactly("posted 1");
    }

    @Test
    void members() {
        assertThat(run(earn("A", "", "1"), earn("B", "MC-900001", "1"), earn("C", "MC-1", "1"),
                earn("D", "mc-000001", "1"), earn("E", "MC-000001 ", "1"),
                reverse("F", "MC-900001", "A")))
                .containsExactly("MISSING_MEMBER", "UNKNOWN_MEMBER", "UNKNOWN_MEMBER",
                        "UNKNOWN_MEMBER", "UNKNOWN_MEMBER", "UNKNOWN_MEMBER");
    }

    @Test
    void theDirectoryIsNotAskedForTextThatIsNoMemberNumber() {
        BatchRules rules = new BatchRules(id -> {
            throw new AssertionError("asked");
        }, new KnownLedger(), Drills.none());
        assertThat(texts(rules.run(List.of(earn("A", "MC-../../x", "1")))))
                .containsExactly("UNKNOWN_MEMBER");
    }

    @ParameterizedTest
    @ValueSource(strings = {"EUR", "usd", "", "USD "})
    void onlyDollarsEarn(String currency) {
        assertThat(run("A,EARN,MC-000001,1.00," + currency + ",,2027-01-04T09:00:00Z,"))
                .containsExactly("UNSUPPORTED_CURRENCY");
    }

    @ParameterizedTest
    @ValueSource(strings = {"+5", ".5", "5.", "1e3", "", "10.005", "12.5O", "1234567890", "--5",
            " 5", "\u0665"})
    void badAmount(String amount) {
        assertThat(run(earn("A", "MC-000001", amount))).containsExactly("BAD_AMOUNT");
    }

    @ParameterizedTest
    @ValueSource(strings = {"0", "0.00", "-45.00", "-0", "-0.01"})
    void amountNotPositive(String amount) {
        assertThat(run(earn("A", "MC-000001", amount))).containsExactly("NOT_POSITIVE");
    }

    @ParameterizedTest
    @CsvSource({"100.5, FRACTIONAL_POINTS", "0.25, FRACTIONAL_POINTS", "5.0, FRACTIONAL_POINTS",
            "-5.5, FRACTIONAL_POINTS", "1.23456789012, FRACTIONAL_POINTS", "5., BAD_AMOUNT",
            ".5, BAD_AMOUNT", "'', BAD_AMOUNT", "x, BAD_AMOUNT", "+5, BAD_AMOUNT",
            "1234567890, BAD_AMOUNT", "0, NOT_POSITIVE", "-5, NOT_POSITIVE", "-0, NOT_POSITIVE",
            "999999999, INSUFFICIENT_BALANCE"})
    void redeemValues(String points, String reason) {
        assertThat(run(redeem("A", "MC-000001", points))).containsExactly(reason);
    }

    @Test
    void redemptionNeedsTheBalanceAtItsPlaceInTheFile() {
        assertThat(run(redeem("A", "MC-000001", "1"), earn("B", "MC-000001", "100"),
                redeem("C", "MC-000001", "101"), redeem("D", "MC-000001", "100"),
                redeem("E", "MC-000001", "1")))
                .containsExactly("INSUFFICIENT_BALANCE", "posted 100", "INSUFFICIENT_BALANCE",
                        "posted -100", "INSUFFICIENT_BALANCE");
    }

    @Test
    void aReversalCanOverdrawAndNewPointsCoverIt() {
        assertThat(run(earn("A", "MC-000001", "100"), redeem("B", "MC-000001", "60"),
                reverse("C", "MC-000001", "A"), redeem("D", "MC-000001", "1"),
                earn("E", "MC-000001", "61"), redeem("F", "MC-000001", "1")))
                .containsExactly("posted 100", "posted -60", "posted -100",
                        "INSUFFICIENT_BALANCE", "posted 61", "posted -1");
    }

    @Test
    void theFirstFailedCheckDecides() {
        assertThat(run(
                "A,NOPE,,x,EUR,,never,",
                "B,EARN,,x,EUR,,never,",
                "C,EARN,,x,EUR,,2027-01-04T09:00:00Z,",
                "D,EARN,MC-900001,x,EUR,,2027-01-04T09:00:00Z,",
                "E,EARN,MC-000001,x,EUR,,2027-01-04T09:00:00Z,",
                "F,EARN,MC-000001,-1.005,USD,,2027-01-04T09:00:00Z,",
                "G,REDEEM,MC-000001,,,-1.5,2027-01-04T09:00:00Z,",
                "H,REVERSE,MC-900001,,,,2027-01-04T09:00:00Z,Z",
                "A,NOPE,,x,EUR,,never,other"))
                .containsExactly("UNKNOWN_TYPE", "BAD_TIME", "MISSING_MEMBER", "UNKNOWN_MEMBER",
                        "UNSUPPORTED_CURRENCY", "BAD_AMOUNT", "FRACTIONAL_POINTS",
                        "UNKNOWN_MEMBER", "ID_CONFLICT");
    }

    @Test
    void theOrderOfTheReversalChecks() {
        // Each failing record also fails a later check.
        assertThat(run(earn("A", "MC-000001", "10"), reverse("R", "MC-000001", "A"),
                earn("X", "MC-000001", "0"), reverse("B", "MC-000002", "X"),
                reverse("C", "MC-000002", "R"), reverse("D", "MC-000002", "A"),
                earn("E", "MC-000001", "10"), reverse("F", "MC-000002", "E")))
                .containsExactly("posted 10", "posted -10", "NOT_POSITIVE", "TARGET_NOT_POSTED",
                        "REVERSAL_OF_REVERSAL", "ALREADY_REVERSED", "posted 10",
                        "MEMBER_MISMATCH");
    }

    @Test
    void repeats() {
        String rejected = earn("B", "MC-000001", "0");
        assertThat(run(earn("A", "MC-000001", "10"), earn("A", "MC-000001", "10"),
                earn("A", "MC-000001", "10.0"), earn("A", "MC-000001", "10"), rejected, rejected,
                earn("B", "MC-000001", "5"),
                "C,EARN,MC-000001,1,USD,,2027-01-04T09:00:00Z,",
                "C,EARN,MC-000001,1,USD,9,2027-01-04T09:00:00Z,"))
                .containsExactly("posted 10", "ignored", "ID_CONFLICT", "ignored", "NOT_POSITIVE",
                        "ignored", "ID_CONFLICT", "posted 1", "ID_CONFLICT");
    }

    @Test
    void aFieldThatShouldBeEmptyIsNoReasonToReject() {
        assertThat(run("A,EARN,MC-000001,10,USD,77,2027-01-04T09:00:00Z,Z",
                "B,REDEEM,MC-000001,x,EUR,3,2027-01-04T09:00:00Z,Z",
                "C,REVERSE,MC-000001,x,EUR,y,2027-01-04T09:00:00Z,B"))
                .containsExactly("posted 10", "posted -3", "posted 3");
    }

    @Test
    void anEarlyReversalWaitsForTheEndOfTheFile() {
        BatchOutcome outcome = outcome(Drills.none(), new KnownLedger(),
                reverse("R", "MC-000001", "A"), reverse("R", "MC-000001", "A"),
                earn("A", "MC-000001", "10"), redeem("B", "MC-000001", "10"));
        assertThat(texts(outcome)).containsExactly("posted -10", "ignored", "posted 10",
                "posted -10");
        assertThat(outcome.postings()).extracting(Posting::line).containsExactly(3, 4, 1);
    }

    @Test
    void aReversalWithoutATargetIsAnOrphan() {
        assertThat(run(reverse("R", "MC-000001", "Z"), reverse("S", "MC-000001", "")))
                .containsExactly("ORPHAN_REVERSAL", "ORPHAN_REVERSAL");
    }

    @Test
    void doubleReversalsNormalAndWaiting() {
        assertThat(run(reverse("R1", "MC-000001", "A"), reverse("R2", "MC-000001", "A"),
                earn("A", "MC-000001", "10"), reverse("R3", "MC-000001", "A")))
                .containsExactly("ALREADY_REVERSED", "ALREADY_REVERSED", "posted 10",
                        "posted -10");
        assertThat(run(reverse("R1", "MC-000001", "A"), reverse("R2", "MC-000001", "A"),
                earn("A", "MC-000001", "10")))
                .containsExactly("posted -10", "ALREADY_REVERSED", "posted 10");
    }

    @Test
    void chainedReversals() {
        // R waits for A. S names R while R still waits. T names S, which is rejected.
        assertThat(run(reverse("R", "MC-000001", "A"), reverse("S", "MC-000001", "R"),
                earn("A", "MC-000001", "10"), reverse("T", "MC-000001", "S")))
                .containsExactly("posted -10", "TARGET_NOT_POSTED", "posted 10",
                        "TARGET_NOT_POSTED");
        // Q waits for R, which comes later and waits itself. On the second try Q comes first.
        assertThat(run(reverse("Q", "MC-000001", "R"), reverse("R", "MC-000001", "A"),
                earn("A", "MC-000001", "10")))
                .containsExactly("TARGET_NOT_POSTED", "posted -10", "posted 10");
        // Q waits for R, which is posted before the end of the file.
        assertThat(run(reverse("Q", "MC-000001", "R"), earn("A", "MC-000001", "10"),
                reverse("R", "MC-000001", "A")))
                .containsExactly("REVERSAL_OF_REVERSAL", "posted 10", "posted -10");
    }

    @Test
    void aReversalOfItself() {
        assertThat(run(reverse("R", "MC-000001", "R"))).containsExactly("TARGET_NOT_POSTED");
    }

    @Test
    void aReversalTakesThePointsPostedThen() {
        KnownLedger known = new KnownLedger();
        String[] old = earn("A", "MC-000001", "10").split(",", -1);
        known.addPosted(TransactionRecord.of(old, 0), 999, false);
        known.setBalance("MC-000001", 999);
        assertThat(texts(outcome(Drills.none(), known, reverse("R", "MC-000001", "A"),
                reverse("S", "MC-000001", "A"), earn("A", "MC-000001", "10"),
                earn("A", "MC-000001", "11"))))
                .containsExactly("posted -999", "ALREADY_REVERSED", "ignored", "ID_CONFLICT");
    }

    @Test
    void drillHalfUp() {
        assertThat(run(new Drills("half-up"), earn("A", "MC-000001", "100.50"),
                earn("B", "MC-000001", "100.49"))).containsExactly("posted 101", "posted 100");
    }

    @Test
    void drillReplayPostedTwice() {
        String rejected = earn("B", "MC-000001", "0");
        assertThat(run(new Drills("replay-posted-twice"), earn("A", "MC-000001", "10"),
                earn("A", "MC-000001", "10"), rejected, rejected, reverse("R", "MC-000001", "Z"),
                reverse("R", "MC-000001", "Z"), earn("Z", "MC-000001", "1")))
                .containsExactly("posted 10", "posted 10", "NOT_POSITIVE", "ignored", "posted -1",
                        "ignored", "posted 1");
    }

    @Test
    void drillEarlyReversalDropped() {
        assertThat(run(new Drills("early-reversal-dropped"), reverse("R", "MC-000001", "A"),
                earn("A", "MC-000001", "10"))).containsExactly("ORPHAN_REVERSAL", "posted 10");
    }

    @Test
    void drillChecksReordered() {
        assertThat(run(new Drills("checks-reordered"),
                "A,EARN,,x,USD,,2027-01-04T09:00:00Z,", "B,EARN,,1,USD,,2027-01-04T09:00:00Z,",
                "C,EARN,,1,USD,,never,", redeem("D", "MC-000001", "5")))
                .containsExactly("BAD_AMOUNT", "MISSING_MEMBER", "BAD_TIME",
                        "INSUFFICIENT_BALANCE");
    }

    @Test
    void drillOverdraftAllowed() {
        assertThat(run(new Drills("overdraft-allowed"), redeem("A", "MC-000001", "5")))
                .containsExactly("posted -5");
    }
}
