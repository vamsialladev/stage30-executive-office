package com.meridian.loyalty.modern.rules;

/** Why a record is rejected, in the order of the checks. */
public enum Reason {
    MALFORMED,
    ID_CONFLICT,
    UNKNOWN_TYPE,
    BAD_TIME,
    MISSING_MEMBER,
    UNKNOWN_MEMBER,
    UNSUPPORTED_CURRENCY,
    BAD_AMOUNT,
    FRACTIONAL_POINTS,
    NOT_POSITIVE,
    INSUFFICIENT_BALANCE,
    ORPHAN_REVERSAL,
    TARGET_NOT_POSTED,
    REVERSAL_OF_REVERSAL,
    ALREADY_REVERSED,
    MEMBER_MISMATCH
}
