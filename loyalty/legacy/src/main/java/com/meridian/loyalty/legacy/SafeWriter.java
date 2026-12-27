package com.meridian.loyalty.legacy;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Writes the outputs and then the state. Everything goes to temporary files first. They are moved
 * into place only when all of them are complete, the state last.
 */
final class SafeWriter {
    private SafeWriter() {
    }

    static void write(Path outFolder, Map<String, String> outputs, Path stateFile, String state)
            throws RefusedException {
        Path stateTarget = stateFile.toAbsolutePath();
        Map<Path, Path> temporaryToTarget = new LinkedHashMap<Path, Path>();
        List<Path> placedOutputs = new ArrayList<Path>();
        try {
            createFolder(outFolder);
            createFolder(stateTarget.getParent());
            for (Map.Entry<String, String> output : outputs.entrySet()) {
                writeTemporary(outFolder.resolve(output.getKey()), output.getValue(),
                        temporaryToTarget);
            }
            Path stateTemporary = writeTemporary(stateTarget, state, temporaryToTarget);

            for (Map.Entry<Path, Path> entry : temporaryToTarget.entrySet()) {
                if (!entry.getKey().equals(stateTemporary)) {
                    move(entry.getKey(), entry.getValue());
                    placedOutputs.add(entry.getValue());
                }
            }
            move(stateTemporary, stateTarget);
        } catch (IOException e) {
            deleteQuietly(temporaryToTarget.keySet());
            deleteQuietly(placedOutputs);
            throw new RefusedException(Refusal.IO_ERROR, e);
        }
    }

    private static Path writeTemporary(Path target, String text, Map<Path, Path> temporaryToTarget)
            throws IOException {
        if (Files.isDirectory(target)) {
            throw new IOException("a folder has the name of a file to write");
        }
        Path temporary = target.resolveSibling(target.getFileName() + ".tmp");
        temporaryToTarget.put(temporary, target);
        Files.write(temporary, text.getBytes(StandardCharsets.UTF_8));
        return temporary;
    }

    private static void createFolder(Path folder) throws IOException {
        if (!Files.isDirectory(folder)) {
            Files.createDirectories(folder);
        }
    }

    private static void move(Path from, Path to) throws IOException {
        try {
            Files.move(from, to, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(from, to, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static void deleteQuietly(Iterable<Path> files) {
        for (Path file : files) {
            try {
                Files.deleteIfExists(file);
            } catch (IOException e) {
                // The run has failed already. That is what gets reported.
                continue;
            }
        }
    }
}
