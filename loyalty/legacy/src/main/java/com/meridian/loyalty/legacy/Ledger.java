package com.meridian.loyalty.legacy;

import java.time.LocalDate;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.SortedMap;
import java.util.TreeMap;

/** Everything the service knows, in memory. The state file is its saved form. */
final class Ledger {
    private final Map<String, Transaction> transactions = new HashMap<String, Transaction>();
    private final Set<String> reversedIds = new HashSet<String>();
    private final SortedMap<String, Long> balances = new TreeMap<String, Long>(Text.BYTE_ORDER);
    private final Map<String, LocalDate> lastActivity = new HashMap<String, LocalDate>();
    /** Month to run date. */
    private final SortedMap<String, String> expiryRuns =
            new TreeMap<String, String>(Text.BYTE_ORDER);
    /** Month to member to negative points. */
    private final Map<String, SortedMap<String, Long>> expiryEntries =
            new HashMap<String, SortedMap<String, Long>>();

    /** The transaction that owns this ID, or null if the ID was never seen. */
    Transaction find(String txnId) {
        return transactions.get(txnId);
    }

    /** Gives the ID to this record for good. */
    Transaction own(TxnRecord record) {
        Transaction transaction = new Transaction(record);
        transactions.put(record.txnId(), transaction);
        return transaction;
    }

    void post(Transaction transaction, long signedPoints) {
        TxnRecord record = transaction.record();
        transaction.markPosted(signedPoints);
        addToBalance(record.memberId(), signedPoints);
        if (record.isReversal()) {
            reversedIds.add(record.reversesTxnId());
        } else {
            noteActivity(record.memberId(), Dates.dateOfTime(record.eventTime()));
        }
    }

    boolean isReversed(String txnId) {
        return reversedIds.contains(txnId);
    }

    long balanceOf(String memberId) {
        Long balance = balances.get(memberId);
        return balance == null ? 0 : balance.longValue();
    }

    long sumOfBalances() {
        long sum = 0;
        for (Long balance : balances.values()) {
            sum = Math.addExact(sum, balance.longValue());
        }
        return sum;
    }

    /** The latest date of a posted earning or redemption, or null. */
    LocalDate lastActivityOf(String memberId) {
        return lastActivity.get(memberId);
    }

    boolean hasExpiryRun(String month) {
        return expiryRuns.containsKey(month);
    }

    void addExpiryRun(String month, String runDate) {
        expiryRuns.put(month, runDate);
        expiryEntries.put(month, new TreeMap<String, Long>(Text.BYTE_ORDER));
    }

    void addExpiryEntry(String month, String memberId, long negativePoints) {
        expiryEntries.get(month).put(memberId, Long.valueOf(negativePoints));
        addToBalance(memberId, negativePoints);
    }

    Collection<Transaction> transactions() {
        return transactions.values();
    }

    SortedMap<String, Long> balances() {
        return balances;
    }

    SortedMap<String, String> expiryRuns() {
        return expiryRuns;
    }

    SortedMap<String, Long> expiryEntriesOf(String month) {
        return expiryEntries.get(month);
    }

    private void addToBalance(String memberId, long points) {
        balances.put(memberId, Long.valueOf(Math.addExact(balanceOf(memberId), points)));
    }

    private void noteActivity(String memberId, LocalDate date) {
        LocalDate latest = lastActivity.get(memberId);
        if (latest == null || date.isAfter(latest)) {
            lastActivity.put(memberId, date);
        }
    }
}
