package com.meridian.loyalty.legacy;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/** Reads a batch file (contract, section 1). */
final class BatchFile {
    private BatchFile() {
    }

    /** The lines after the header. The first one is line number 1. */
    static List<String> read(Path file) throws RefusedException {
        byte[] bytes;
        try {
            bytes = Files.readAllBytes(file);
        } catch (IOException e) {
            throw new RefusedException(Refusal.BAD_FILE, e);
        }
        String text = Text.decode(bytes);
        if (text == null) {
            throw new RefusedException(Refusal.BAD_FILE);
        }
        List<String> lines = Text.lines(text);
        if (lines.isEmpty() || !lines.get(0).equals(TxnRecord.HEADER)) {
            throw new RefusedException(Refusal.BAD_FILE);
        }
        return lines.subList(1, lines.size());
    }
}
