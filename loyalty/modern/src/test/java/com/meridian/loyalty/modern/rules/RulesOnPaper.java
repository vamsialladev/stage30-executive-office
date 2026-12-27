package com.meridian.loyalty.modern.rules;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.TreeMap;

import com.meridian.loyalty.modern.Drills;

/** Runs the rules in memory and gives one short text for each record, such as "3 ID_CONFLICT". */
final class RulesOnPaper {

    static final String TIME = "2027-01-04T09:00:00Z";

    private static final Map<String, Level> MEMBERS = Map.of("MC-000001", Level.LEVEL_1,
            "MC-000002", Level.LEVEL_2, "MC-000003", Level.LEVEL_3);

    private RulesOnPaper() {
    }

    static List<String> run(String... lines) {
        return run(Drills.none(), lines);
    }

    static List<String> run(Drills drills, String... lines) {
        return texts(outcome(drills, new KnownLedger(), lines));
    }

    static BatchOutcome outcome(Drills drills, KnownLedger known, String... lines) {
        return new BatchRules(id -> Optional.ofNullable(MEMBERS.get(id)), known, drills)
                .run(List.of(lines));
    }

    static List<String> texts(BatchOutcome outcome) {
        Map<Integer, String> byLine = new TreeMap<>();
        outcome.postings().forEach(one -> byLine.put(one.line(), "posted " + one.points()));
        outcome.rejected().forEach(one -> byLine.put(one.line(), one.reason().name()));
        outcome.ignored().forEach(one -> byLine.put(one.line(), "ignored"));
        return new ArrayList<>(byLine.values());
    }

    static String earn(String id, String member, String amount) {
        return id + ",EARN," + member + "," + amount + ",USD,," + TIME + ",";
    }

    static String redeem(String id, String member, String points) {
        return id + ",REDEEM," + member + ",,," + points + "," + TIME + ",";
    }

    static String reverse(String id, String member, String target) {
        return id + ",REVERSE," + member + ",,,," + TIME + "," + target;
    }
}
