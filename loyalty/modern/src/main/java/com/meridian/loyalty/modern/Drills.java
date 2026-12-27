package com.meridian.loyalty.modern;

import java.math.RoundingMode;
import java.util.Set;

import org.slf4j.LoggerFactory;

/**
 * The planted mistakes and crashes of LOYALTY_DRILL, all in this class. The rest of the program
 * only asks its questions. With an empty setting every answer is the normal one.
 */
public final class Drills {

    private static final String HALF_UP = "half-up";
    private static final String REPLAY_POSTED_TWICE = "replay-posted-twice";
    private static final String EARLY_REVERSAL_DROPPED = "early-reversal-dropped";
    private static final String CHECKS_REORDERED = "checks-reordered";
    private static final String OVERDRAFT_ALLOWED = "overdraft-allowed";
    private static final String CRASH_IN_BATCH = "crash-in-batch";
    private static final String CRASH_AFTER_PUBLISH = "crash-after-publish";

    private static final Set<String> KNOWN = Set.of("", HALF_UP, REPLAY_POSTED_TWICE,
            EARLY_REVERSAL_DROPPED, CHECKS_REORDERED, OVERDRAFT_ALLOWED, CRASH_IN_BATCH,
            CRASH_AFTER_PUBLISH);

    private static final int EXIT_CODE_OF_A_CRASH = 137;

    private final String name;

    public Drills(String name) {
        if (!KNOWN.contains(name)) {
            throw new IllegalArgumentException("LOYALTY_DRILL has an unknown value");
        }
        this.name = name;
        if (!name.isEmpty()) {
            LoggerFactory.getLogger(Drills.class)
                    .warn("DRILL {} is on. This program makes a planted mistake.", name);
        }
    }

    public static Drills none() {
        return new Drills("");
    }

    /** Empty in normal use. */
    public String name() {
        return name;
    }

    public RoundingMode rounding() {
        return is(HALF_UP) ? RoundingMode.HALF_UP : RoundingMode.HALF_EVEN;
    }

    public boolean postsReplaysAgain() {
        return is(REPLAY_POSTED_TWICE);
    }

    public boolean dropsEarlyReversals() {
        return is(EARLY_REVERSAL_DROPPED);
    }

    public boolean checksMemberLast() {
        return is(CHECKS_REORDERED);
    }

    public boolean allowsOverdraft() {
        return is(OVERDRAFT_ALLOWED);
    }

    public void afterHalfOfThePostings() {
        if (is(CRASH_IN_BATCH)) {
            Runtime.getRuntime().halt(EXIT_CODE_OF_A_CRASH);
        }
    }

    public void afterHandingToTheBroker() {
        if (is(CRASH_AFTER_PUBLISH)) {
            Runtime.getRuntime().halt(EXIT_CODE_OF_A_CRASH);
        }
    }

    private boolean is(String drill) {
        return name.equals(drill);
    }
}
