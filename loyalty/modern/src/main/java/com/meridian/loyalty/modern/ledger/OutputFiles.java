package com.meridian.loyalty.modern.ledger;

import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.meridian.loyalty.modern.Json;
import com.meridian.loyalty.modern.rules.BatchOutcome;
import com.meridian.loyalty.modern.rules.BatchOutcome.Posting;

/** Writes the output files of section 3 of the contract as text. */
public final class OutputFiles {

    static final String REJECTED = "rejected.csv";

    private OutputFiles() {
    }

    /** The five files of one batch, by name. */
    static Map<String, String> ofBatch(BatchOutcome outcome, List<Balance> balances,
                                       Summary summary) {
        Map<String, String> files = new LinkedHashMap<>();
        files.put("postings.csv", postings(outcome));
        files.put(REJECTED, rejected(outcome));
        files.put("ignored.csv", ignored(outcome));
        files.put("balances.csv", balances(balances));
        files.put("summary.json", Json.write(summary.figures()) + "\n");
        return files;
    }

    /** Also used for all balances now. */
    public static String balances(List<Balance> balances) {
        StringBuilder csv = new StringBuilder("member_id,points\n");
        for (Balance balance : balances) {
            line(csv, balance.memberId(), balance.points());
        }
        return csv.toString();
    }

    private static String postings(BatchOutcome outcome) {
        StringBuilder csv = new StringBuilder("line,txn_id,member_id,type,points\n");
        outcome.postings().stream().sorted(Comparator.comparingInt(Posting::line))
                .forEach(posting -> line(csv, posting.line(), posting.record().txnId(),
                        posting.record().memberId(), posting.record().type(), posting.points()));
        return csv.toString();
    }

    private static String rejected(BatchOutcome outcome) {
        StringBuilder csv = new StringBuilder("line,txn_id,reason\n");
        outcome.rejected().forEach(one -> line(csv, one.line(), one.txnId(), one.reason()));
        return csv.toString();
    }

    private static String ignored(BatchOutcome outcome) {
        StringBuilder csv = new StringBuilder("line,txn_id\n");
        outcome.ignored().forEach(one -> line(csv, one.line(), one.txnId()));
        return csv.toString();
    }

    private static void line(StringBuilder csv, Object... fields) {
        for (int i = 0; i < fields.length; i++) {
            csv.append(i == 0 ? "" : ",").append(fields[i]);
        }
        csv.append('\n');
    }
}
