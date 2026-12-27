package com.meridian.loyalty.legacy;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** The monthly expiry run (rules, section 8). */
final class ExpiryRun {
    private static final int MONTHS_WITHOUT_ACTIVITY = 24;

    private ExpiryRun() {
    }

    /** Posts the entries of this month. A month that already ran is left as it is. */
    static void run(Ledger ledger, String runDate) {
        String month = Dates.monthOf(runDate);
        if (ledger.hasExpiryRun(month)) {
            return;
        }
        LocalDate date = Dates.date(runDate);
        List<String> dueMembers = new ArrayList<String>();
        for (Map.Entry<String, Long> entry : ledger.balances().entrySet()) {
            if (entry.getValue().longValue() > 0
                    && isDue(ledger.lastActivityOf(entry.getKey()), date)) {
                dueMembers.add(entry.getKey());
            }
        }
        ledger.addExpiryRun(month, runDate);
        for (String memberId : dueMembers) {
            ledger.addExpiryEntry(month, memberId, -ledger.balanceOf(memberId));
        }
    }

    /** plusMonths takes the last day of the month if the day does not exist. */
    static boolean isDue(LocalDate lastActivity, LocalDate runDate) {
        return lastActivity != null
                && !runDate.isBefore(lastActivity.plusMonths(MONTHS_WITHOUT_ACTIVITY));
    }
}
