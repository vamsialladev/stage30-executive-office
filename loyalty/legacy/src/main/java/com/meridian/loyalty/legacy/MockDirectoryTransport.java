package com.meridian.loyalty.legacy;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * MOCK. Stands in for the network call to the member directory, a SOAP service of another team.
 * It takes a SOAP request and gives back a recorded answer from a folder.
 */
final class MockDirectoryTransport {
    private static final String NOT_FOUND = "NOT_FOUND.xml";

    private final Path folder;

    /** MOCK: without the folder or NOT_FOUND.xml, the directory is unavailable. */
    MockDirectoryTransport(Path folder) throws RefusedException {
        if (!Files.isDirectory(folder) || !Files.isRegularFile(folder.resolve(NOT_FOUND))) {
            throw new RefusedException(Refusal.DIRECTORY_UNAVAILABLE);
        }
        this.folder = folder;
    }

    byte[] send(byte[] request) throws IOException {
        String memberId = SoapMessages.value(SoapMessages.body(request), "memberId");
        if (!MemberDirectory.isMemberNumber(memberId)) {
            throw new IOException("not a member number");
        }
        Path answer = folder.resolve(memberId + ".xml");
        if (Files.notExists(answer)) {
            answer = folder.resolve(NOT_FOUND);
        }
        return Files.readAllBytes(answer);
    }
}
