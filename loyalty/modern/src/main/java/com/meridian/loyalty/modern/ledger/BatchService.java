package com.meridian.loyalty.modern.ledger;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.OneAtATime;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.directory.MemberDirectory;
import com.meridian.loyalty.modern.events.TransactionEvents;
import com.meridian.loyalty.modern.ledger.LedgerStore.Loaded;
import com.meridian.loyalty.modern.rules.BatchFile;
import com.meridian.loyalty.modern.rules.BatchOutcome;
import com.meridian.loyalty.modern.rules.BatchRules;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/** Takes a batch file or a file of events, and gives back what was stored. */
@Service
public class BatchService {

    /** New is false if this is the first answer once more. */
    public record Answer(boolean isNew, Summary summary) {
    }

    public record RejectedRecord(int line, String txnId, String reason) {
    }

    private static final Logger LOG = LoggerFactory.getLogger(BatchService.class);

    private final OneAtATime turn;
    private final BatchStore batches;
    private final LedgerStore ledger;
    private final MemberDirectory directory;
    private final Drills drills;

    BatchService(OneAtATime turn, BatchStore batches, LedgerStore ledger,
                 MemberDirectory directory, Drills drills) {
        this.turn = turn;
        this.batches = batches;
        this.ledger = ledger;
        this.directory = directory;
        this.drills = drills;
    }

    public Answer takeFile(String key, byte[] body) {
        return take(key, "csv", body, BatchFile.read(body));
    }

    public Answer takeEvents(String key, byte[] body) {
        return take(key, "events", body, TransactionEvents.read(body));
    }

    private Answer take(String key, String source, byte[] body, List<String> lines) {
        String sha256 = sha256(body);
        Answer answer = turn.change(() -> batches.find(key)
                .map(stored -> firstAnswer(stored, sha256))
                .orElseGet(() -> post(key, source, sha256, lines)));
        Summary summary = answer.summary();
        LOG.info("Batch {}: records {}, posted {}, ignored {}, rejected {}",
                answer.isNew() ? "posted" : "was here before", summary.records(),
                summary.posted(), summary.ignored(), summary.rejected());
        return answer;
    }

    private static Answer firstAnswer(BatchStore.Stored stored, String sha256) {
        if (!stored.contentSha256().equals(sha256)) {
            throw new Refusal(Refusal.Code.KEY_CONFLICT,
                    "This Idempotency-Key was used with other content.");
        }
        return new Answer(false, stored.summary());
    }

    private Answer post(String key, String source, String sha256, List<String> lines) {
        directory.requireAvailable();
        Loaded loaded = ledger.load(lines);
        BatchOutcome outcome =
                new BatchRules(directory::levelOf, loaded.known(), drills).run(lines);
        Summary summary = Summary.of(outcome, ledger.sumOfEntries());

        batches.add(key, source, sha256, summary);
        ledger.write(key, outcome, loaded.rowNumbers());
        requireReconciled(summary);
        batches.addFiles(key, OutputFiles.ofBatch(outcome, ledger.balances(), summary));
        return new Answer(true, summary);
    }

    /** Compares the figures with what the database now holds. A difference undoes the batch. */
    private void requireReconciled(Summary summary) {
        if (!summary.everyRecordCounted() || summary.pointsAfter() != ledger.sumOfEntries()) {
            throw new IllegalStateException("The batch does not reconcile");
        }
    }

    public Optional<Summary> summary(String id) {
        return batches.find(id).map(BatchStore.Stored::summary);
    }

    public Optional<byte[]> file(String id, String name) {
        return batches.file(id, name);
    }

    /** Read back from the stored file, which also holds lines without an ID of their own. */
    public List<RejectedRecord> rejected(String id) {
        String csv = new String(batches.file(id, OutputFiles.REJECTED).orElseThrow(),
                StandardCharsets.UTF_8);
        List<RejectedRecord> rejected = new ArrayList<>();
        for (String line : csv.substring(csv.indexOf('\n') + 1).split("\n")) {
            if (!line.isEmpty()) {
                String[] fields = line.split(",", -1);
                rejected.add(new RejectedRecord(Integer.parseInt(fields[0]), fields[1], fields[2]));
            }
        }
        return rejected;
    }

    private static String sha256(byte[] content) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(content));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
