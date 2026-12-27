package com.meridian.loyalty.modern.rules;

import java.util.HashMap;
import java.util.Map;

/** What is known before a batch about the IDs and members in it. The batch adds to it as it runs. */
public final class KnownLedger {

    /** A used ID. Rejected until it is posted. */
    static final class Known {
        final TransactionRecord record;
        boolean posted;
        long points;
        boolean reversed;

        Known(TransactionRecord record) {
            this.record = record;
        }
    }

    private final Map<String, Known> transactions = new HashMap<>();
    private final Map<String, Long> balances = new HashMap<>();

    public void addPosted(TransactionRecord record, long points, boolean reversed) {
        Known known = addSeen(record);
        known.posted = true;
        known.points = points;
        known.reversed = reversed;
    }

    public void addRejected(TransactionRecord record) {
        addSeen(record);
    }

    public void setBalance(String memberId, long points) {
        balances.put(memberId, points);
    }

    Known addSeen(TransactionRecord record) {
        Known known = new Known(record);
        transactions.put(record.txnId(), known);
        return known;
    }

    Known find(String txnId) {
        return transactions.get(txnId);
    }

    long balance(String memberId) {
        return balances.getOrDefault(memberId, 0L);
    }

    void addPoints(String memberId, long points) {
        balances.merge(memberId, points, Long::sum);
    }
}
