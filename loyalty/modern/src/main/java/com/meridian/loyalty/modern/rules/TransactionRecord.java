package com.meridian.loyalty.modern.rules;

/** The eight fields of a record, exactly as received. Two records are the same if all fields are. */
public record TransactionRecord(String txnId, String type, String memberId, String amount,
                                String currency, String points, String eventTime,
                                String reversesTxnId) {

    public static final int FIELDS = 8;

    public static final String EARN = "EARN";
    public static final String REDEEM = "REDEEM";
    public static final String REVERSE = "REVERSE";

    /** Takes eight fields, starting at the given place. */
    public static TransactionRecord of(String[] fields, int start) {
        return new TransactionRecord(fields[start], fields[start + 1], fields[start + 2],
                fields[start + 3], fields[start + 4], fields[start + 5], fields[start + 6],
                fields[start + 7]);
    }

    public boolean is(String wantedType) {
        return type.equals(wantedType);
    }
}
