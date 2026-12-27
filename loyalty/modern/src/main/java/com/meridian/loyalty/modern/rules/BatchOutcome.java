package com.meridian.loyalty.modern.rules;

import java.util.List;

/**
 * What one batch did.
 *
 * @param newTransactions the IDs that this batch used up, by line
 * @param postings        in the order in which they were posted. A reversal that waited is late
 * @param rejected        by line
 * @param ignored         by line
 */
public record BatchOutcome(int records, List<NewTransaction> newTransactions,
                           List<Posting> postings, List<Rejected> rejected,
                           List<Ignored> ignored) {

    /** The reason is null if the record was posted. */
    public record NewTransaction(int line, TransactionRecord record, Reason reason) {
    }

    /** The first posting of an ID, or a repeated one, which only a drill makes. */
    public record Posting(int line, TransactionRecord record, long points, Level level,
                          boolean repeated) {
    }

    /** The ID is empty for a malformed line. */
    public record Rejected(int line, String txnId, Reason reason) {
    }

    public record Ignored(int line, String txnId) {
    }

    public long pointsPosted() {
        return postings.stream().mapToLong(Posting::points).sum();
    }
}
