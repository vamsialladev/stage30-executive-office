package com.meridian.loyalty.modern.rules;

import java.util.List;

import com.meridian.loyalty.modern.Refusal;

/** Reads a batch file. The result is one text line for each record, without the header. */
public final class BatchFile {

    static final String HEADER =
            "txn_id,type,member_id,amount,currency,points,event_time,reverses_txn_id";

    private BatchFile() {
    }

    public static List<String> read(byte[] file) {
        List<String> lines = TextLines.of(file).orElseThrow(BatchFile::refused);
        if (!lines.getFirst().equals(HEADER)) {
            throw refused();
        }
        return lines.subList(1, lines.size());
    }

    private static Refusal refused() {
        return new Refusal(Refusal.Code.BAD_FILE, "The batch file is not in the agreed format.");
    }
}
