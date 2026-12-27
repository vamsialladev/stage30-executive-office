package com.meridian.loyalty.modern.ledger;

/** The sum of one member's ledger entries. */
public record Balance(String memberId, long points) {
}
