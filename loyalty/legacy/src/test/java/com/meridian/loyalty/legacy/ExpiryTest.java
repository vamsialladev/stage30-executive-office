package com.meridian.loyalty.legacy;

import static com.meridian.loyalty.legacy.Workbench.earn;
import static com.meridian.loyalty.legacy.Workbench.earnAt;
import static com.meridian.loyalty.legacy.Workbench.redeemAt;
import static com.meridian.loyalty.legacy.Workbench.reverse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public class ExpiryTest {
    private static final String ACTIVITY = "2025-01-31T23:59:59Z";

    @Rule
    public final TemporaryFolder folder = new TemporaryFolder();

    private Workbench bench;

    @Before
    public void setUp() throws Exception {
        bench = new Workbench(folder.getRoot().toPath());
    }

    private static boolean due(String lastActivity, String runDate) {
        return ExpiryRun.isDue(LocalDate.parse(lastActivity), LocalDate.parse(runDate));
    }

    @Test
    public void theDayBeforeIsNotDue() throws Exception {
        bench.batch(earnAt("A", 1, "10", ACTIVITY));
        bench.expire("2027-01-30");
        bench.assertExpired();
        bench.assertBalancesAfterExpiry("MC-000001,10");
    }

    @Test
    public void theSameDayAfter24MonthsIsDue() throws Exception {
        bench.batch(earnAt("A", 1, "10", ACTIVITY));
        bench.expire("2027-01-31");
        bench.assertExpired("MC-000001,-10");
        bench.assertBalancesAfterExpiry("MC-000001,0");
        assertEquals(Workbench.text("circle-state,1",
                "T," + earnAt("A", 1, "10", ACTIVITY) + ",posted,10",
                "R,2027-01,2027-01-31", "E,2027-01,MC-000001,-10", "END,4"),
                Workbench.read(bench.state));
    }

    @Test
    public void leapDayUsesTheLastDayOfTheMonth() {
        assertFalse(due("2024-02-29", "2026-02-27"));
        assertTrue(due("2024-02-29", "2026-02-28"));
        assertFalse(due("2026-02-28", "2028-02-27"));
        assertTrue(due("2026-02-28", "2028-02-28"));
    }

    @Test
    public void theRuleIsCalendarMonthsAndNot730Days() {
        LocalDate activity = LocalDate.of(2023, 6, 1);
        LocalDate after730Days = LocalDate.of(2025, 5, 31);
        assertEquals(730, ChronoUnit.DAYS.between(activity, after730Days));
        assertFalse(ExpiryRun.isDue(activity, after730Days));
        assertTrue(ExpiryRun.isDue(activity, LocalDate.of(2025, 6, 1)));
    }

    @Test
    public void theLatestActivityCountsWhereverItIsInTheFile() throws Exception {
        bench.batch(earnAt("A", 1, "10", "2025-02-01T00:00:00Z"),
                earnAt("B", 1, "10", "2024-01-01T00:00:00Z"));
        bench.expire("2027-01-31");
        bench.assertExpired();
    }

    @Test
    public void redemptionIsActivity() throws Exception {
        bench.batch(earnAt("A", 1, "10", "2024-01-01T00:00:00Z"),
                redeemAt("B", 1, "1", "2025-06-01T00:00:00Z"));
        bench.expire("2027-01-31");
        bench.assertExpired();
    }

    @Test
    public void reversalsAndRejectedRecordsAreNotActivity() throws Exception {
        bench.batch(earnAt("A", 1, "10", "2024-01-01T00:00:00Z"),
                earnAt("B", 1, "7", "2024-01-01T00:00:00Z"), reverse("C", 1, "A"),
                redeemAt("D", 1, "500", "2026-12-01T00:00:00Z"));
        bench.expire("2027-01-31");
        bench.assertExpired("MC-000001,-7");
    }

    @Test
    public void reversedActivityStillCounts() throws Exception {
        bench.batch(earnAt("A", 1, "10", "2024-01-01T00:00:00Z"),
                earnAt("B", 1, "7", "2026-12-01T00:00:00Z"), reverse("C", 1, "B"));
        bench.expire("2027-01-31");
        bench.assertExpired();
    }

    @Test
    public void zeroPointPurchaseIsActivity() throws Exception {
        bench.batch(earnAt("A", 1, "10", "2024-01-01T00:00:00Z"),
                earnAt("B", 1, "0.01", "2026-12-01T00:00:00Z"));
        bench.expire("2027-01-31");
        bench.assertExpired();
    }

    @Test
    public void zeroAndNegativeBalancesAreLeftAlone() throws Exception {
        String old = "2024-01-01T00:00:00Z";
        bench.batch(earnAt("A", 1, "10", old), redeemAt("B", 1, "10", old),
                earnAt("C", 4, "10", old), redeemAt("D", 4, "10", old), reverse("E", 4, "C"));
        bench.expire("2027-01-31");
        bench.assertExpired();
        bench.assertBalancesAfterExpiry("MC-000001,0", "MC-000004,-10");
    }

    @Test
    public void secondRunInAMonthPostsNothingAndShowsTheFirst() throws Exception {
        bench.batch(earnAt("A", 4, "10", "2025-01-01T00:00:00Z"),
                earnAt("B", 1, "20", "2025-01-15T00:00:00Z"));
        bench.expire("2027-01-10");
        bench.assertExpired("MC-000004,-10");
        String state = Workbench.read(bench.state);
        // Member 1 is due on the 15th, but the month already had its run.
        bench.expire("2027-01-31");
        bench.assertExpired("MC-000004,-10");
        bench.assertBalancesAfterExpiry("MC-000001,20", "MC-000004,0");
        assertEquals(state, Workbench.read(bench.state));
        bench.expire("2027-02-01");
        bench.assertExpired("MC-000001,-20");
    }

    @Test
    public void reversalsAfterExpiry() throws Exception {
        String old = "2024-01-01T00:00:00Z";
        bench.batch(earnAt("A", 1, "30", old), redeemAt("B", 1, "10", old),
                earnAt("C", 4, "5", old));
        bench.expire("2027-01-31");
        bench.assertExpired("MC-000001,-20", "MC-000004,-5");

        // The old redemption comes back, the expired purchase makes the balance negative.
        bench.batch(reverse("D", 1, "B"), reverse("E", 4, "C"));
        bench.assertBalances("MC-000001,10", "MC-000004,-5");
        bench.expire("2027-02-28");
        bench.assertExpired("MC-000001,-10");
        bench.assertBalancesAfterExpiry("MC-000001,0", "MC-000004,-5");
    }

    @Test
    public void expiryEntryCannotBeReversed() throws Exception {
        bench.batch(earnAt("A", 1, "30", "2024-01-01T00:00:00Z"));
        bench.expire("2027-01-31");
        bench.batch(reverse("R", 1, "2027-01"));
        bench.assertRejected("1,R,ORPHAN_REVERSAL");
    }

    @Test
    public void runWithoutAStateIsAnEmptyRun() throws Exception {
        bench.expire("2027-01-31");
        bench.assertExpired();
        bench.assertBalancesAfterExpiry();
        assertEquals("circle-state,1\nR,2027-01,2027-01-31\nEND,2\n", Workbench.read(bench.state));
    }

    @Test
    public void runDatedBeforeTheActivityExpiresNothing() throws Exception {
        bench.batch(earn("A", 1, "10"));
        bench.expire("2020-01-31");
        bench.assertExpired();
    }

    @Test
    public void anEarlierMonthMayRunAfterALaterOne() throws Exception {
        bench.expire("2027-02-28");
        bench.expire("2027-01-31");
        assertEquals("circle-state,1\nR,2027-01,2027-01-31\nR,2027-02,2027-02-28\nEND,3\n",
                Workbench.read(bench.state));
    }
}
