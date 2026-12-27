package com.meridian.loyalty.modern.ledger;

import java.util.List;

import com.meridian.loyalty.modern.OneAtATime;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.rules.StateFile;
import com.meridian.loyalty.modern.rules.StateFile.Expiry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/** Writes and takes over the state file that the old service also uses. */
@Service
public class StateService {

    public record TakenOver(int transactions, int members) {
    }

    private static final Logger LOG = LoggerFactory.getLogger(StateService.class);

    private final OneAtATime turn;
    private final LedgerStore ledger;
    private final ExpiryRunStore runs;

    StateService(OneAtATime turn, LedgerStore ledger, ExpiryRunStore runs) {
        this.turn = turn;
        this.ledger = ledger;
        this.runs = runs;
    }

    public String export() {
        return turn.look(() ->
                new StateFile(ledger.used(), runs.all(), ledger.expiries()).write());
    }

    public TakenOver takeOver(byte[] file) {
        StateFile state = StateFile.read(file);
        turn.change(() -> {
            if (ledger.knowsAnyOf(state)) {
                throw new Refusal(Refusal.Code.ALREADY_HERE,
                        "A transaction ID or a member of this state is already here.");
            }
            state.runs().forEach(run -> runs.addIfNew(asRun(run, state.expiries())));
            ledger.writeTakenOver(state);
            return null;
        });
        TakenOver taken = new TakenOver(state.used().size(), state.members().size());
        LOG.info("State taken over: transactions {}, members {}", taken.transactions(),
                taken.members());
        return taken;
    }

    private static ExpiryRun asRun(StateFile.Run run, List<Expiry> expiries) {
        List<Expiry> own = expiries.stream().filter(one -> one.month().equals(run.month()))
                .toList();
        return new ExpiryRun(run.month(), run.runDate(), own.size(),
                own.stream().mapToLong(Expiry::points).sum());
    }
}
