package com.meridian.loyalty.modern.directory;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Optional;

import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.directory.SoapMessages.UnreadableAnswer;
import com.meridian.loyalty.modern.rules.Level;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** MOCK. Answers SOAP requests from a folder of recorded answers instead of a real service. */
public final class MockRecordedDirectory implements MemberDirectory {

    private static final Logger LOG = LoggerFactory.getLogger(MockRecordedDirectory.class);
    private static final String NOT_FOUND_ANSWER = "NOT_FOUND.xml";

    private final Path folder;

    public MockRecordedDirectory(Path folder) {
        this.folder = folder;
        LOG.info("The member directory is a MOCK: recorded answers from a folder");
    }

    @Override
    public void requireAvailable() {
        if (!Files.isRegularFile(folder.resolve(NOT_FOUND_ANSWER))) {
            throw unavailable("the folder or its answer for unknown members is missing");
        }
    }

    @Override
    public Optional<Level> levelOf(String memberId) {
        try {
            byte[] answer = send(SoapMessages.request(memberId));
            return SoapMessages.levelIn(answer, memberId);
        } catch (UnreadableAnswer | IOException problem) {
            throw unavailable(problem instanceof UnreadableAnswer
                    ? problem.getMessage() : "an answer cannot be read");
        }
    }

    /** Stands in for the network: takes a request message, gives back the recorded answer. */
    private byte[] send(byte[] request) throws UnreadableAnswer, IOException {
        Path recorded = folder.resolve(SoapMessages.memberIdIn(request) + ".xml");
        return Files.readAllBytes(
                Files.exists(recorded) ? recorded : folder.resolve(NOT_FOUND_ANSWER));
    }

    private static Refusal unavailable(String why) {
        LOG.warn("MOCK member directory unavailable: {}", why);
        return new Refusal(Refusal.Code.DIRECTORY_UNAVAILABLE,
                "The member directory does not answer as agreed. Nothing was posted.");
    }
}
