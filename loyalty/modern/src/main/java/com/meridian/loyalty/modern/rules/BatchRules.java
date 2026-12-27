package com.meridian.loyalty.modern.rules;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.function.Function;
import java.util.function.Supplier;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.rules.BatchOutcome.Ignored;
import com.meridian.loyalty.modern.rules.BatchOutcome.NewTransaction;
import com.meridian.loyalty.modern.rules.BatchOutcome.Posting;
import com.meridian.loyalty.modern.rules.BatchOutcome.Rejected;
import com.meridian.loyalty.modern.rules.KnownLedger.Known;

/**
 * The rules for the records of one batch (BUSINESS_SPEC.md, sections 3 to 7 and 9). One object
 * handles one batch. Nothing here reads a file or a database.
 */
public final class BatchRules {

    private record Waiting(int line, TransactionRecord record) {
    }

    private final Function<String, Optional<Level>> directory;
    private final KnownLedger known;
    private final Drills drills;

    private final Map<String, Optional<Level>> levels = new HashMap<>();
    private final List<Waiting> waiting = new ArrayList<>();
    private final List<NewTransaction> newTransactions = new ArrayList<>();
    private final List<Posting> postings = new ArrayList<>();
    private final List<Rejected> rejected = new ArrayList<>();
    private final List<Ignored> ignored = new ArrayList<>();

    /** The directory is asked once for each member that a check needs. */
    public BatchRules(Function<String, Optional<Level>> directory, KnownLedger known,
                      Drills drills) {
        this.directory = directory;
        this.known = known;
        this.drills = drills;
    }

    public BatchOutcome run(List<String> lines) {
        int line = 0;
        for (String text : lines) {
            line++;
            handle(line, text.split(",", -1));
        }
        // Second try, in file order. Each one sees what the one before it did.
        for (Waiting early : waiting) {
            handleReversal(early.line(), early.record(), true);
        }
        newTransactions.sort(Comparator.comparingInt(NewTransaction::line));
        rejected.sort(Comparator.comparingInt(Rejected::line));
        return new BatchOutcome(lines.size(), newTransactions, postings, rejected, ignored);
    }

    private void handle(int line, String[] fields) {
        if (fields.length != TransactionRecord.FIELDS || fields[0].isEmpty()) {
            rejected.add(new Rejected(line, "", Reason.MALFORMED));
            return;
        }
        TransactionRecord record = TransactionRecord.of(fields, 0);
        Known first = known.find(record.txnId());
        if (first != null) {
            handleRepeat(line, record, first);
            return;
        }
        known.addSeen(record);
        Reason failure = firstFailure(record);
        if (failure != null) {
            reject(line, record, failure);
        } else if (record.is(TransactionRecord.REVERSE)) {
            handleReversal(line, record, false);
        } else {
            post(line, record, points(record));
        }
    }

    private void handleRepeat(int line, TransactionRecord record, Known first) {
        if (!record.equals(first.record)) {
            rejected.add(new Rejected(line, record.txnId(), Reason.ID_CONFLICT));
        } else if (first.posted && drills.postsReplaysAgain()) {
            addPosting(line, record, first.points, true);
        } else {
            ignored.add(new Ignored(line, record.txnId()));
        }
    }

    /** Checks 4 to 11. Null if all pass. */
    private Reason firstFailure(TransactionRecord record) {
        if (!isKnownType(record)) {
            return Reason.UNKNOWN_TYPE;
        }
        if (!FieldFormats.isEventTime(record.eventTime())) {
            return Reason.BAD_TIME;
        }
        Reason failure = drills.checksMemberLast()
                ? firstOf(valueFailure(record), () -> memberFailure(record))
                : firstOf(memberFailure(record), () -> valueFailure(record));
        if (failure == null && record.is(TransactionRecord.REDEEM) && !drills.allowsOverdraft()
                && known.balance(record.memberId()) < Long.parseLong(record.points())) {
            return Reason.INSUFFICIENT_BALANCE;
        }
        return failure;
    }

    private static Reason firstOf(Reason first, Supplier<Reason> second) {
        return first != null ? first : second.get();
    }

    private static boolean isKnownType(TransactionRecord record) {
        return record.is(TransactionRecord.EARN) || record.is(TransactionRecord.REDEEM)
                || record.is(TransactionRecord.REVERSE);
    }

    /** Checks 6 and 7. */
    private Reason memberFailure(TransactionRecord record) {
        if (record.memberId().isEmpty()) {
            return Reason.MISSING_MEMBER;
        }
        if (!FieldFormats.isMemberNumber(record.memberId())
                || levelOf(record.memberId()).isEmpty()) {
            return Reason.UNKNOWN_MEMBER;
        }
        return null;
    }

    /** Checks 8 to 10. A reversal has none of them. */
    static Reason valueFailure(TransactionRecord record) {
        return switch (record.type()) {
            case TransactionRecord.EARN -> earnFailure(record);
            case TransactionRecord.REDEEM -> redeemFailure(record);
            default -> null;
        };
    }

    private static Reason earnFailure(TransactionRecord record) {
        if (!record.currency().equals("USD")) {
            return Reason.UNSUPPORTED_CURRENCY;
        }
        if (!FieldFormats.isAmount(record.amount())) {
            return Reason.BAD_AMOUNT;
        }
        return FieldFormats.cents(record.amount()) > 0 ? null : Reason.NOT_POSITIVE;
    }

    private static Reason redeemFailure(TransactionRecord record) {
        if (!FieldFormats.isPointsNumber(record.points())) {
            return Reason.BAD_AMOUNT;
        }
        if (record.points().contains(".")) {
            return Reason.FRACTIONAL_POINTS;
        }
        return Long.parseLong(record.points()) > 0 ? null : Reason.NOT_POSITIVE;
    }

    /** Checks 12 to 16. */
    private void handleReversal(int line, TransactionRecord record, boolean secondTry) {
        Known target = known.find(record.reversesTxnId());
        if (target == null && !secondTry && !drills.dropsEarlyReversals()) {
            waiting.add(new Waiting(line, record));
        } else if (target == null) {
            reject(line, record, Reason.ORPHAN_REVERSAL);
        } else if (!target.posted) {
            reject(line, record, Reason.TARGET_NOT_POSTED);
        } else if (target.record.is(TransactionRecord.REVERSE)) {
            reject(line, record, Reason.REVERSAL_OF_REVERSAL);
        } else if (target.reversed) {
            reject(line, record, Reason.ALREADY_REVERSED);
        } else if (!target.record.memberId().equals(record.memberId())) {
            reject(line, record, Reason.MEMBER_MISMATCH);
        } else {
            target.reversed = true;
            post(line, record, -target.points);
        }
    }

    private long points(TransactionRecord record) {
        if (record.is(TransactionRecord.REDEEM)) {
            return -Long.parseLong(record.points());
        }
        return FieldFormats.earnedPoints(FieldFormats.cents(record.amount()),
                levelOf(record.memberId()).orElseThrow(), drills.rounding());
    }

    private void post(int line, TransactionRecord record, long points) {
        Known own = known.find(record.txnId());
        own.posted = true;
        own.points = points;
        newTransactions.add(new NewTransaction(line, record, null));
        addPosting(line, record, points, false);
    }

    private void addPosting(int line, TransactionRecord record, long points, boolean repeated) {
        known.addPoints(record.memberId(), points);
        // A drill can repeat a posting of an earlier batch, whose member was not looked up now.
        Level level = levelOf(record.memberId()).orElse(null);
        postings.add(new Posting(line, record, points, level, repeated));
    }

    private void reject(int line, TransactionRecord record, Reason reason) {
        newTransactions.add(new NewTransaction(line, record, reason));
        rejected.add(new Rejected(line, record.txnId(), reason));
    }

    private Optional<Level> levelOf(String memberId) {
        return levels.computeIfAbsent(memberId, directory);
    }
}
