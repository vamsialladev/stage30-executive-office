package com.meridian.loyalty.modern.rules;

/** Member levels. The rate is points per dollar times 10,000. All rates are made up. */
public enum Level {
    LEVEL_1(10_000),
    LEVEL_2(15_000),
    LEVEL_3(20_000);

    private final long rate;

    Level(long rate) {
        this.rate = rate;
    }

    public long rate() {
        return rate;
    }
}
