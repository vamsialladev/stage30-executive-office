package com.meridian.loyalty.modern.rules;

import java.time.LocalDate;

/** Points expire after 24 calendar months without activity. This is not a number of days. */
public final class ExpiryRule {

    private static final int MONTHS_WITHOUT_ACTIVITY = 24;

    private ExpiryRule() {
    }

    /** If the day does not exist 24 months later, plusMonths takes the last day of the month. */
    public static boolean isDue(LocalDate lastActivity, LocalDate runDate) {
        return !runDate.isBefore(lastActivity.plusMonths(MONTHS_WITHOUT_ACTIVITY));
    }
}
