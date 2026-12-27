package com.meridian.loyalty.legacy;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/** Reads and writes the state file (contract, section 5). A damaged file is refused, never repaired. */
final class StateFile {
    private static final String FIRST_LINE = "circle-state,1";
    private static final String POSTED = "posted";
    private static final String REJECTED = "rejected";

    /** Whole numbers as this program writes them: no plus, no leading zero, no "-0". */
    private static final Pattern WHOLE = Pattern.compile("0|-?[1-9][0-9]{0,17}");

    private static final int TRANSACTION_FIELDS = 1 + TxnRecord.FIELD_COUNT + 2;
    private static final int RUN_FIELDS = 3;
    private static final int ENTRY_FIELDS = 4;

    private StateFile() {
    }

    /** A state file that does not exist yet is an empty ledger. */
    static Ledger read(Path file) throws RefusedException {
        if (Files.notExists(file)) {
            return new Ledger();
        }
        byte[] bytes;
        try {
            bytes = Files.readAllBytes(file);
        } catch (IOException e) {
            throw new RefusedException(Refusal.BAD_STATE, e);
        }
        return parse(bytes);
    }

    static Ledger parse(byte[] bytes) throws RefusedException {
        String text = Text.decode(bytes);
        require(text != null && text.endsWith("\n"));
        List<String> lines = Text.lines(text);
        int last = lines.size() - 1;
        require(last >= 1);
        require(lines.get(0).equals(FIRST_LINE));
        require(lines.get(last).equals("END," + last));
        try {
            return parseBody(lines.subList(1, last));
        } catch (ArithmeticException e) {
            // The sums do not fit. No real run can write such a file.
            throw new RefusedException(Refusal.BAD_STATE, e);
        }
    }

    private static Ledger parseBody(List<String> lines) throws RefusedException {
        Ledger ledger = new Ledger();
        char section = 'T';
        String previousKey = null;
        for (String line : lines) {
            String[] fields = Text.fields(line);
            require(fields[0].length() == 1);
            char kind = fields[0].charAt(0);
            if (kind != section) {
                require((section == 'T' && (kind == 'R' || kind == 'E'))
                        || (section == 'R' && kind == 'E'));
                section = kind;
                previousKey = null;
            }
            String key;
            if (kind == 'T') {
                key = readTransaction(ledger, line, fields);
            } else if (kind == 'R') {
                key = readRun(ledger, fields);
            } else {
                key = readEntry(ledger, fields);
            }
            // Rising order also shows a repeated ID, month or entry.
            require(previousKey == null || Text.BYTE_ORDER.compare(previousKey, key) < 0);
            previousKey = key;
        }
        ledger.sumOfBalances();
        return ledger;
    }

    private static String readTransaction(Ledger ledger, String line, String[] fields)
            throws RefusedException {
        require(fields.length == TRANSACTION_FIELDS);
        String status = fields[TRANSACTION_FIELDS - 2];
        String number = fields[TRANSACTION_FIELDS - 1];
        String ending = "," + status + "," + number;
        TxnRecord record = TxnRecord.parse(line.substring(2, line.length() - ending.length()));
        require(record != null);
        long points = whole(number);
        if (status.equals(POSTED)) {
            requirePostable(record, points);
            ledger.post(ledger.own(record), points);
        } else {
            require(status.equals(REJECTED) && points == 0);
            ledger.own(record).markRejected();
        }
        return record.txnId();
    }

    /** A posted record passed checks 4 to 7 once, so it must still read that way. */
    private static void requirePostable(TxnRecord record, long points) throws RefusedException {
        require(record.hasKnownType());
        require(Dates.dateOfTime(record.eventTime()) != null);
        require(MemberDirectory.isMemberNumber(record.memberId()));
        require(!record.type().equals(TxnRecord.EARN) || points >= 0);
        require(!record.type().equals(TxnRecord.REDEEM) || points < 0);
    }

    private static String readRun(Ledger ledger, String[] fields) throws RefusedException {
        require(fields.length == RUN_FIELDS);
        String month = fields[1];
        String runDate = fields[2];
        require(Dates.date(runDate) != null && Dates.monthOf(runDate).equals(month));
        ledger.addExpiryRun(month, runDate);
        return month;
    }

    private static String readEntry(Ledger ledger, String[] fields) throws RefusedException {
        require(fields.length == ENTRY_FIELDS);
        String month = fields[1];
        String memberId = fields[2];
        long points = whole(fields[3]);
        require(ledger.hasExpiryRun(month));
        require(MemberDirectory.isMemberNumber(memberId));
        require(points < 0);
        ledger.addExpiryEntry(month, memberId, points);
        return month + "," + memberId;
    }

    private static long whole(String text) throws RefusedException {
        require(WHOLE.matcher(text).matches());
        return Long.parseLong(text);
    }

    private static void require(boolean condition) throws RefusedException {
        if (!condition) {
            throw new RefusedException(Refusal.BAD_STATE);
        }
    }

    static String write(Ledger ledger) {
        List<Transaction> transactions = new ArrayList<Transaction>(ledger.transactions());
        Collections.sort(transactions, new Comparator<Transaction>() {
            @Override
            public int compare(Transaction left, Transaction right) {
                return Text.BYTE_ORDER.compare(left.record().txnId(), right.record().txnId());
            }
        });

        StringBuilder out = new StringBuilder();
        int count = 1;
        out.append(FIRST_LINE).append('\n');
        for (Transaction transaction : transactions) {
            if (transaction.status() == Transaction.Status.OPEN) {
                throw new IllegalStateException("a record was left open");
            }
            out.append("T,").append(transaction.record().line())
                    .append(',').append(transaction.isPosted() ? POSTED : REJECTED)
                    .append(',').append(transaction.points()).append('\n');
            count++;
        }
        for (Map.Entry<String, String> run : ledger.expiryRuns().entrySet()) {
            out.append("R,").append(run.getKey()).append(',').append(run.getValue()).append('\n');
            count++;
        }
        for (String month : ledger.expiryRuns().keySet()) {
            for (Map.Entry<String, Long> entry : ledger.expiryEntriesOf(month).entrySet()) {
                out.append("E,").append(month).append(',').append(entry.getKey())
                        .append(',').append(entry.getValue()).append('\n');
                count++;
            }
        }
        out.append("END,").append(count).append('\n');
        return out.toString();
    }
}
