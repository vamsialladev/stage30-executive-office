package com.meridian.loyalty.modern.ledger;

import java.time.LocalDate;

/** The first answer of a month's run. The points are the sum of its entries, zero or negative. */
public record ExpiryRun(String month, LocalDate runDate, int members, long points) {
}
