package com.meridian.loyalty.legacy;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.SortedMap;

/** The content of the output files, by file name (contract, sections 3 and 4). */
final class OutputFiles {
    private static final String MEMBER_HEADER = "member_id,points";

    private OutputFiles() {
    }

    static Map<String, String> ofBatch(BatchRun run, Ledger ledger) {
        Map<String, String> files = new LinkedHashMap<String, String>();
        files.put("postings.csv", csv("line,txn_id,member_id,type,points", run.postings()));
        files.put("rejected.csv", csv("line,txn_id,reason", run.rejected()));
        files.put("ignored.csv", csv("line,txn_id", run.ignored()));
        files.put("balances.csv", csv(MEMBER_HEADER, ledger.balances()));
        files.put("summary.json", run.summary() + "\n");
        return files;
    }

    static Map<String, String> ofExpiry(String month, Ledger ledger) {
        Map<String, String> files = new LinkedHashMap<String, String>();
        files.put("expiry.csv", csv(MEMBER_HEADER, ledger.expiryEntriesOf(month)));
        files.put("balances_after_expiry.csv", csv(MEMBER_HEADER, ledger.balances()));
        return files;
    }

    private static String csv(String header, SortedMap<?, ?> rows) {
        StringBuilder out = new StringBuilder(header).append('\n');
        for (Map.Entry<?, ?> row : rows.entrySet()) {
            out.append(row.getKey()).append(',').append(row.getValue()).append('\n');
        }
        return out.toString();
    }
}
