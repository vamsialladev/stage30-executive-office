package com.meridian.loyalty.legacy;

/** One readable record: its eight fields exactly as received. */
final class TxnRecord {
    static final String HEADER =
            "txn_id,type,member_id,amount,currency,points,event_time,reverses_txn_id";
    static final String EARN = "EARN";
    static final String REDEEM = "REDEEM";
    static final String REVERSE = "REVERSE";

    static final int FIELD_COUNT = 8;

    private final String line;
    private final String[] fields;

    private TxnRecord(String line, String[] fields) {
        this.line = line;
        this.fields = fields;
    }

    /** Check 1: eight fields and an ID. Returns null for a malformed line. */
    static TxnRecord parse(String line) {
        String[] fields = Text.fields(line);
        if (fields.length != FIELD_COUNT || fields[0].isEmpty()) {
            return null;
        }
        return new TxnRecord(line, fields);
    }

    /** The eight fields with commas, as received. */
    String line() {
        return line;
    }

    /** Same content: all eight fields are equal. Fields hold no commas, so the lines are equal. */
    boolean sameContent(TxnRecord other) {
        return line.equals(other.line);
    }

    String txnId() {
        return fields[0];
    }

    String type() {
        return fields[1];
    }

    String memberId() {
        return fields[2];
    }

    String amount() {
        return fields[3];
    }

    String currency() {
        return fields[4];
    }

    String points() {
        return fields[5];
    }

    String eventTime() {
        return fields[6];
    }

    String reversesTxnId() {
        return fields[7];
    }

    boolean hasKnownType() {
        return type().equals(EARN) || type().equals(REDEEM) || type().equals(REVERSE);
    }

    boolean isReversal() {
        return type().equals(REVERSE);
    }
}
