package com.meridian.loyalty.modern.rules;

import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import com.meridian.loyalty.modern.Refusal;

/** The state file that both services share (SERVICE_CONTRACT.md, section 5). Never repaired. */
public record StateFile(List<Used> used, List<Run> runs, List<Expiry> expiries) {

    /** A used ID. The points are signed, and 0 if the record was rejected. */
    public record Used(TransactionRecord record, boolean posted, long points) {
    }

    public record Run(String month, LocalDate runDate) {
    }

    public record Expiry(String month, String memberId, long points) {
    }

    private static final String FIRST_LINE = "circle-state,1";
    private static final Pattern NUMBER = Pattern.compile("0|-?[1-9][0-9]{0,14}");
    private static final int FIELDS_OF_T = 1 + TransactionRecord.FIELDS + 2;

    /** Members with at least one posted transaction. */
    public Set<String> members() {
        return used.stream().filter(Used::posted).map(one -> one.record().memberId())
                .collect(Collectors.toSet());
    }

    public String write() {
        List<String> lines = new ArrayList<>();
        lines.add(FIRST_LINE);
        for (Used one : used) {
            TransactionRecord record = one.record();
            lines.add(String.join(",", "T", record.txnId(), record.type(), record.memberId(),
                    record.amount(), record.currency(), record.points(), record.eventTime(),
                    record.reversesTxnId(), one.posted() ? "posted" : "rejected",
                    String.valueOf(one.points())));
        }
        runs.forEach(run -> lines.add("R," + run.month() + "," + run.runDate()));
        expiries.forEach(one -> lines.add(
                "E," + one.month() + "," + one.memberId() + "," + one.points()));
        lines.add("END," + lines.size());
        return String.join("\n", lines) + "\n";
    }

    /** Refuses a file that breaks the format, its order, or what the rules can have produced. */
    public static StateFile read(byte[] file) {
        List<String> lines = TextLines.of(file).orElseThrow(StateFile::refused);
        int last = lines.size() - 1;
        require(last > 0 && lines.getFirst().equals(FIRST_LINE)
                && lines.get(last).equals("END," + last));
        StateFile state = new StateFile(new ArrayList<>(), new ArrayList<>(), new ArrayList<>());
        for (String line : lines.subList(1, last)) {
            state.add(line.split(",", -1));
        }
        state.requirePossible();
        return state;
    }

    private void add(String[] fields) {
        switch (fields[0]) {
            case "T" -> addUsed(fields);
            case "R" -> addRun(fields);
            case "E" -> addExpiry(fields);
            default -> throw refused();
        }
    }

    private void addUsed(String[] fields) {
        require(fields.length == FIELDS_OF_T && runs.isEmpty() && expiries.isEmpty());
        String status = fields[FIELDS_OF_T - 2];
        TransactionRecord record = TransactionRecord.of(fields, 1);
        require(!record.txnId().isEmpty() && (status.equals("posted") || status.equals("rejected")));
        require(used.isEmpty() || isBefore(used.getLast().record().txnId(), record.txnId()));
        used.add(new Used(record, status.equals("posted"), number(fields[FIELDS_OF_T - 1])));
    }

    private void addRun(String[] fields) {
        require(fields.length == 3 && expiries.isEmpty());
        LocalDate date = FieldFormats.date(fields[2]).orElseThrow(StateFile::refused);
        require(fields[2].startsWith(fields[1] + "-") && fields[1].length() == 7);
        require(runs.isEmpty() || isBefore(runs.getLast().month(), fields[1]));
        runs.add(new Run(fields[1], date));
    }

    private void addExpiry(String[] fields) {
        require(fields.length == 4 && FieldFormats.isMemberNumber(fields[2]));
        Expiry one = new Expiry(fields[1], fields[2], number(fields[3]));
        require(one.points() < 0 && (expiries.isEmpty()
                || isBefore(expiries.getLast().month() + expiries.getLast().memberId(),
                        one.month() + one.memberId())));
        expiries.add(one);
    }

    /** What a ledger cannot hold, or could not undo later, must not get in. */
    private void requirePossible() {
        Map<String, Used> byId = new HashMap<>();
        used.forEach(one -> byId.put(one.record().txnId(), one));
        Set<String> reversed = new HashSet<>();
        for (Used one : used) {
            require(one.posted() ? isPossiblePosting(one, byId, reversed) : one.points() == 0);
        }
        Set<String> months = runs.stream().map(Run::month).collect(Collectors.toSet());
        Set<String> members = members();
        for (Expiry one : expiries) {
            require(months.contains(one.month()) && members.contains(one.memberId()));
        }
    }

    private static boolean isPossiblePosting(Used one, Map<String, Used> byId,
                                             Set<String> reversed) {
        TransactionRecord record = one.record();
        if (!FieldFormats.isMemberNumber(record.memberId())
                || !FieldFormats.isEventTime(record.eventTime())) {
            return false;
        }
        return switch (record.type()) {
            case TransactionRecord.EARN -> BatchRules.valueFailure(record) == null
                    && one.points() >= 0;
            case TransactionRecord.REDEEM -> BatchRules.valueFailure(record) == null
                    && one.points() == -Long.parseLong(record.points());
            case TransactionRecord.REVERSE -> {
                Used target = byId.get(record.reversesTxnId());
                yield target != null && target.posted()
                        && !target.record().is(TransactionRecord.REVERSE)
                        && target.record().memberId().equals(record.memberId())
                        && one.points() == -target.points()
                        && reversed.add(record.reversesTxnId());
            }
            default -> false;
        };
    }

    private static long number(String text) {
        require(NUMBER.matcher(text).matches());
        return Long.parseLong(text);
    }

    /** By UTF-8 bytes. Equal is not before, so a repeated key is refused too. */
    private static boolean isBefore(String first, String second) {
        return Arrays.compareUnsigned(first.getBytes(StandardCharsets.UTF_8),
                second.getBytes(StandardCharsets.UTF_8)) < 0;
    }

    private static void require(boolean fine) {
        if (!fine) {
            throw refused();
        }
    }

    private static Refusal refused() {
        return new Refusal(Refusal.Code.BAD_STATE, "The state file is not in the agreed format.");
    }
}
