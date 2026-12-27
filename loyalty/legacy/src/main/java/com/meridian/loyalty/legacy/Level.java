package com.meridian.loyalty.legacy;

import java.math.BigDecimal;
import java.math.RoundingMode;

/** A member's level and its made-up earning rate (synthetic, unverified, assumption). */
enum Level {
    LEVEL_1(10000),
    LEVEL_2(15000),
    LEVEL_3(20000);

    private static final BigDecimal DIVISOR = new BigDecimal(1000000);

    private final BigDecimal rate;

    Level(int rate) {
        this.rate = new BigDecimal(rate);
    }

    /** Points = cents x rate / 1,000,000, rounded once. An exact half goes to the even number. */
    long pointsFor(BigDecimal amount) {
        BigDecimal cents = amount.movePointRight(2);
        return cents.multiply(rate).divide(DIVISOR, 0, RoundingMode.HALF_EVEN).longValueExact();
    }

    /** The level with this name, or null. */
    static Level named(String name) {
        for (Level level : values()) {
            if (level.name().equals(name)) {
                return level;
            }
        }
        return null;
    }
}
