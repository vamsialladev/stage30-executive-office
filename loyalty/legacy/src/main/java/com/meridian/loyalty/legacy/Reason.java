package com.meridian.loyalty.legacy;

/** Why one record was rejected, in the order of the checks (rules, section 9). */
enum Reason {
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
