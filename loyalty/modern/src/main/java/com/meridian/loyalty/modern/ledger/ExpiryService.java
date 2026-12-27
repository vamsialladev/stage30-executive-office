package com.meridian.loyalty.modern.ledger;

import java.time.LocalDate;
import java.util.List;
import java.util.Optional;

import com.meridian.loyalty.modern.OneAtATime;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.rules.ExpiryRule;
import com.meridian.loyalty.modern.rules.FieldFormats;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/** The monthly expiry run. The first run of a month stands, also if another date is given later. */
@Service
public class ExpiryService {

    /** New is false if this month ran before. */
    public record Answer(boolean isNew, ExpiryRun run) {
    }

    private static final Logger LOG = LoggerFactory.getLogger(ExpiryService.class);
    private static final int LENGTH_OF_MONTH = 7;

    private final OneAtATime turn;
    private final LedgerStore ledger;
    private final ExpiryRunStore runs;

    ExpiryService(OneAtATime turn, LedgerStore ledger, ExpiryRunStore runs) {
        this.turn = turn;
        this.ledger = ledger;
        this.runs = runs;
    }

    public Answer run(String date) {
        LocalDate runDate = FieldFormats.date(date).orElseThrow(() -> new Refusal(
                Refusal.Code.BAD_DATE, "The run date must be a real date, YYYY-MM-DD."));
        String month = date.substring(0, LENGTH_OF_MONTH);
        Answer answer = turn.change(() -> runs.find(month)
                .map(first -> new Answer(false, first))
                .orElseGet(() -> new Answer(true, expire(month, runDate))));
        LOG.info("Expiry run {}: {}, members {}", month,
                answer.isNew() ? "done" : "was done before", answer.run().members());
        return answer;
    }

    private ExpiryRun expire(String month, LocalDate runDate) {
        if (ledger.missesAnEventTime()) {
            throw new Refusal(Refusal.Code.EVENT_TIME_MISSING, "A posted earning or redemption has"
                    + " no event time, so the latest activity is not known.");
        }
        List<Balance> expired = ledger.positiveBalances().stream()
                .filter(member -> ExpiryRule.isDue(member.lastActivity(), runDate))
                .map(member -> new Balance(member.memberId(), -member.points()))
                .toList();
        ExpiryRun run = new ExpiryRun(month, runDate, expired.size(),
                expired.stream().mapToLong(Balance::points).sum());
        runs.addIfNew(run);
        ledger.writeExpired(month, expired);
        return run;
    }

    /** The file expiry.csv of a month that had a run. */
    public Optional<String> file(String month) {
        return turn.look(() -> runs.find(month)
                .map(run -> OutputFiles.balances(runs.entries(month))));
    }
}
