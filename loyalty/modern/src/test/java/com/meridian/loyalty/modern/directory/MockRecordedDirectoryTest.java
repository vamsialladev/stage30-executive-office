package com.meridian.loyalty.modern.directory;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.rules.Level;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class MockRecordedDirectoryTest {

    private static final Path RECORDED = Path.of("src/test/resources/contract/MOCK_member_directory");
    private static final String MEMBER = "MC-000001";

    @TempDir
    Path folder;

    private MemberDirectory directory;
    private String goodAnswer;

    @BeforeEach
    void copyOneAnswer() throws IOException {
        Files.copy(RECORDED.resolve("NOT_FOUND.xml"), folder.resolve("NOT_FOUND.xml"));
        goodAnswer = Files.readString(RECORDED.resolve(MEMBER + ".xml"));
        directory = new MockRecordedDirectory(folder);
    }

    private void answer(String xml) throws IOException {
        Files.writeString(folder.resolve(MEMBER + ".xml"), xml);
    }

    private void assertUnavailable() {
        assertThatThrownBy(() -> directory.levelOf(MEMBER))
                .isInstanceOfSatisfying(Refusal.class, refusal -> assertThat(refusal.code())
                        .isEqualTo(Refusal.Code.DIRECTORY_UNAVAILABLE));
    }

    @Test
    void levels() throws IOException {
        directory.requireAvailable();
        assertThat(directory.levelOf(MEMBER)).isEmpty();
        answer(goodAnswer);
        assertThat(directory.levelOf(MEMBER)).contains(Level.LEVEL_1);
        answer(goodAnswer.replace("LEVEL_1", "LEVEL_3"));
        assertThat(directory.levelOf(MEMBER)).contains(Level.LEVEL_3);
    }

    @Test
    void theRequestIsASoapMessage() throws Exception {
        String request = new String(SoapMessages.request(MEMBER), StandardCharsets.UTF_8);
        assertThat(request).contains("soap:Envelope").contains("urn:meridian:member-directory:v1");
        assertThat(SoapMessages.memberIdIn(SoapMessages.request(MEMBER))).isEqualTo(MEMBER);
    }

    @Test
    void answersThatCannotBeTrusted() throws IOException {
        Path secret = Files.writeString(folder.resolve("secret.txt"), "LEVEL_1");
        for (String xml : new String[] {"", "not xml", goodAnswer.substring(0, 200),
                goodAnswer.replace("LEVEL_1", "LEVEL_9"), goodAnswer.replace(MEMBER, "MC-000002"),
                goodAnswer.replace("member-directory:v1", "member-directory:v2"),
                goodAnswer.replace("m:level", "m:rank"),
                goodAnswer.replace("<soap:Envelope", "<!DOCTYPE x><soap:Envelope"),
                goodAnswer.replace("<soap:Envelope", "<!DOCTYPE x [<!ENTITY e SYSTEM \""
                        + secret.toUri() + "\">]><soap:Envelope").replace("LEVEL_1", "&e;"),
                Files.readString(folder.resolve("NOT_FOUND.xml")).replace("MEMBER_NOT", "BUSY")}) {
            answer(xml);
            assertUnavailable();
        }
    }

    @Test
    void aMissingFolderOrFaultAnswer() throws IOException {
        Files.delete(folder.resolve("NOT_FOUND.xml"));
        assertThatThrownBy(directory::requireAvailable).isInstanceOf(Refusal.class);
        assertUnavailable();
        assertThatThrownBy(new MockRecordedDirectory(folder.resolve("nowhere"))::requireAvailable)
                .isInstanceOf(Refusal.class);
    }
}
