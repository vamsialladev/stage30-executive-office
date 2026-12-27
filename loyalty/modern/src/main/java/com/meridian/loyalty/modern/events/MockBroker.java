package com.meridian.loyalty.modern.events;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.List;

import org.slf4j.LoggerFactory;

/** MOCK. A folder with one file for each topic, one event for each line. */
public final class MockBroker {

    private final Path folder;

    public MockBroker(Path folder) {
        this.folder = folder;
        LoggerFactory.getLogger(MockBroker.class)
                .info("The event broker is a MOCK: files in a folder");
    }

    /** Returns when the events are on disk. After a failure the file is as it was. */
    void append(String topic, List<String> events) {
        ByteBuffer lines = ByteBuffer.wrap(
                (String.join("\n", events) + "\n").getBytes(StandardCharsets.UTF_8));
        try {
            Files.createDirectories(folder);
            try (FileChannel file = FileChannel.open(folder.resolve(topic + ".ndjson"),
                    StandardOpenOption.CREATE, StandardOpenOption.WRITE)) {
                long end = file.size();
                try {
                    file.position(end);
                    while (lines.hasRemaining()) {
                        file.write(lines);
                    }
                    file.force(true);
                } catch (IOException failed) {
                    file.truncate(end);
                    throw failed;
                }
            }
        } catch (IOException failed) {
            throw new UncheckedIOException("The MOCK broker folder cannot be written", failed);
        }
    }
}
