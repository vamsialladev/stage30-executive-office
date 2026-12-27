package com.meridian.loyalty.legacy;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.SortedMap;
import java.util.TreeMap;
import java.util.regex.Pattern;

/** Handles the records of one batch in file order (rules, sections 2 to 9). */
final class BatchRun {
    private static final Pattern AMOUNT = Pattern.compile("-?[0-9]{1,9}(\\.[0-9]{1,2})?");
    private static final Pattern POINTS = Pattern.compile("-?[0-9]{1,9}(\\.[0-9]+)?");

    private final Ledger ledger;
    private final MemberDirectory directory;

    /** Reversals whose target was not seen yet, by line. */
    private final SortedMap<Integer, Transaction> waiting = new TreeMap<Integer, Transaction>();

    /** Output lines by line number, without the line number itself. */
    private final SortedMap<Integer, String> postings = new TreeMap<Integer, String>();
    private final SortedMap<Integer, String> rejected = new TreeMap<Integer, String>();
    private final SortedMap<Integer, String> ignored = new TreeMap<Integer, String>();

    private int recordCount;
    private long pointsBefore;
    private long pointsPosted;

    BatchRun(Ledger ledger, MemberDirectory directory) {
        this.ledger = ledger;
        this.directory = directory;
    }

    void run(List<String> lines) throws RefusedException {
        recordCount = lines.size();
        pointsBefore = ledger.sumOfBalances();
        int lineNumber = 0;
        for (String line : lines) {
            lineNumber++;
            handle(lineNumber, line);
        }
        retryWaiting();
        if (!isReconciled()) {
            throw new IllegalStateException("not reconciled");
        }
    }

    private void handle(int lineNumber, String line) throws RefusedException {
        TxnRecord record = TxnRecord.parse(line);
        if (record == null) {
            reject(lineNumber, "", Reason.MALFORMED);
            return;
        }
        Transaction first = ledger.find(record.txnId());
        if (first != null) {
            if (first.record().sameContent(record)) {
                ignored.put(Integer.valueOf(lineNumber), record.txnId());
            } else {
                reject(lineNumber, record.txnId(), Reason.ID_CONFLICT);
            }
            return;
        }

        Transaction transaction = ledger.own(record);
        Reason reason = checkTypeAndTime(record);
        if (reason == null) {
            reason = checkMemberAndPost(lineNumber, transaction);
        }
        if (reason == Reason.ORPHAN_REVERSAL) {
            waiting.put(Integer.valueOf(lineNumber), transaction);
        } else if (reason != null) {
            reject(lineNumber, transaction, reason);
        }
    }

    /** Checks 4 and 5. */
    private static Reason checkTypeAndTime(TxnRecord record) {
        if (!record.hasKnownType()) {
            return Reason.UNKNOWN_TYPE;
        }
        if (Dates.dateOfTime(record.eventTime()) == null) {
            return Reason.BAD_TIME;
        }
        return null;
    }

    /** Checks 6 and 7, then those of the type. Returns null if the record was posted. */
    private Reason checkMemberAndPost(int lineNumber, Transaction transaction)
            throws RefusedException {
        TxnRecord record = transaction.record();
        if (record.memberId().isEmpty()) {
            return Reason.MISSING_MEMBER;
        }
        Level level = directory.levelOf(record.memberId());
        if (level == null) {
            return Reason.UNKNOWN_MEMBER;
        }
        if (record.isReversal()) {
            return reverse(lineNumber, transaction);
        }
        if (record.type().equals(TxnRecord.EARN)) {
            return earn(lineNumber, transaction, level);
        }
        return redeem(lineNumber, transaction);
    }

    /** Checks 8 to 10 for an earning. */
    private Reason earn(int lineNumber, Transaction transaction, Level level) {
        TxnRecord record = transaction.record();
        if (!record.currency().equals("USD")) {
            return Reason.UNSUPPORTED_CURRENCY;
        }
        if (!AMOUNT.matcher(record.amount()).matches()) {
            return Reason.BAD_AMOUNT;
        }
        BigDecimal amount = new BigDecimal(record.amount());
        if (amount.signum() <= 0) {
            return Reason.NOT_POSITIVE;
        }
        post(lineNumber, transaction, level.pointsFor(amount));
        return null;
    }

    /** Checks 9 to 11 for a redemption. */
    private Reason redeem(int lineNumber, Transaction transaction) {
        TxnRecord record = transaction.record();
        if (!POINTS.matcher(record.points()).matches()) {
            return Reason.BAD_AMOUNT;
        }
        if (record.points().indexOf('.') >= 0) {
            return Reason.FRACTIONAL_POINTS;
        }
        long points = Long.parseLong(record.points());
        if (points <= 0) {
            return Reason.NOT_POSITIVE;
        }
        if (ledger.balanceOf(record.memberId()) < points) {
            return Reason.INSUFFICIENT_BALANCE;
        }
        post(lineNumber, transaction, -points);
        return null;
    }

    /** Checks 12 to 16. ORPHAN_REVERSAL means that the target was not seen so far. */
    private Reason reverse(int lineNumber, Transaction transaction) {
        TxnRecord record = transaction.record();
        Transaction target = ledger.find(record.reversesTxnId());
        if (target == null) {
            return Reason.ORPHAN_REVERSAL;
        }
        if (!target.isPosted()) {
            return Reason.TARGET_NOT_POSTED;
        }
        if (target.record().isReversal()) {
            return Reason.REVERSAL_OF_REVERSAL;
        }
        if (ledger.isReversed(record.reversesTxnId())) {
            return Reason.ALREADY_REVERSED;
        }
        if (!target.record().memberId().equals(record.memberId())) {
            return Reason.MEMBER_MISMATCH;
        }
        post(lineNumber, transaction, -target.points());
        return null;
    }

    /** The second and last try, in file order. Each one sees what the one before it did. */
    private void retryWaiting() {
        for (Map.Entry<Integer, Transaction> entry : waiting.entrySet()) {
            int lineNumber = entry.getKey().intValue();
            Reason reason = reverse(lineNumber, entry.getValue());
            if (reason != null) {
                reject(lineNumber, entry.getValue(), reason);
            }
        }
    }

    private void post(int lineNumber, Transaction transaction, long signedPoints) {
        TxnRecord record = transaction.record();
        ledger.post(transaction, signedPoints);
        pointsPosted = Math.addExact(pointsPosted, signedPoints);
        postings.put(Integer.valueOf(lineNumber), record.txnId() + "," + record.memberId()
                + "," + record.type() + "," + signedPoints);
    }

    private void reject(int lineNumber, Transaction transaction, Reason reason) {
        transaction.markRejected();
        reject(lineNumber, transaction.record().txnId(), reason);
    }

    private void reject(int lineNumber, String txnId, Reason reason) {
        rejected.put(Integer.valueOf(lineNumber), txnId + "," + reason);
    }

    private boolean isReconciled() {
        return recordCount == postings.size() + ignored.size() + rejected.size()
                && pointsBefore + pointsPosted == ledger.sumOfBalances();
    }

    SortedMap<Integer, String> postings() {
        return postings;
    }

    SortedMap<Integer, String> rejected() {
        return rejected;
    }

    SortedMap<Integer, String> ignored() {
        return ignored;
    }

    /** One line of JSON. It holds only numbers, so nothing needs escaping. */
    String summary() {
        return "{\"records\":" + recordCount
                + ",\"posted\":" + postings.size()
                + ",\"ignored\":" + ignored.size()
                + ",\"rejected\":" + rejected.size()
                + ",\"points_before\":" + pointsBefore
                + ",\"points_posted\":" + pointsPosted
                + ",\"points_after\":" + ledger.sumOfBalances() + "}";
    }
}
