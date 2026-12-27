package com.meridian.loyalty.legacy;

/** A used transaction ID: the record that owns it and what became of it. */
final class Transaction {

    /** OPEN is a record still being checked, or a reversal that waits for its target. */
    enum Status { OPEN, POSTED, REJECTED }

    private final TxnRecord record;
    private Status status = Status.OPEN;
    private long points;

    Transaction(TxnRecord record) {
        this.record = record;
    }

    TxnRecord record() {
        return record;
    }

    boolean isPosted() {
        return status == Status.POSTED;
    }

    Status status() {
        return status;
    }

    /** The signed points. 0 unless posted. */
    long points() {
        return points;
    }

    void markPosted(long signedPoints) {
        status = Status.POSTED;
        points = signedPoints;
    }

    void markRejected() {
        status = Status.REJECTED;
    }
}
