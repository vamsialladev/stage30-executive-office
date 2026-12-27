package com.meridian.loyalty.modern.ledger;

import java.util.LinkedHashMap;
import java.util.Map;

import com.meridian.loyalty.modern.rules.BatchOutcome;

/** The figures of one batch. */
public record Summary(int records, int posted, int ignored, int rejected, long pointsBefore,
                      long pointsPosted, long pointsAfter) {

    static Summary of(BatchOutcome outcome, long pointsBefore) {
        long pointsPosted = outcome.pointsPosted();
        return new Summary(outcome.records(), outcome.postings().size(),
                outcome.ignored().size(), outcome.rejected().size(), pointsBefore, pointsPosted,
                pointsBefore + pointsPosted);
    }

    boolean everyRecordCounted() {
        return records == posted + ignored + rejected;
    }

    /** With the names and the order of summary.json. */
    public Map<String, Object> figures() {
        Map<String, Object> figures = new LinkedHashMap<>();
        figures.put("records", records);
        figures.put("posted", posted);
        figures.put("ignored", ignored);
        figures.put("rejected", rejected);
        figures.put("points_before", pointsBefore);
        figures.put("points_posted", pointsPosted);
        figures.put("points_after", pointsAfter);
        return figures;
    }
}
