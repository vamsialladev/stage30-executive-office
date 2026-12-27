package com.meridian.loyalty.modern.rules;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Optional;

/** Splits a file into lines, by the strict rules that all files here share. */
public final class TextLines {

    private TextLines() {
    }

    /**
     * The lines of a UTF-8 file. Only the line feed ends a line, and the last line may leave it
     * out. Nothing is returned if the file is empty, is not valid UTF-8, or holds a carriage
     * return or a zero character.
     */
    public static Optional<List<String>> of(byte[] file) {
        String text;
        try {
            text = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(file)).toString();
        } catch (CharacterCodingException notUtf8) {
            return Optional.empty();
        }
        if (text.isEmpty() || text.indexOf('\r') >= 0 || text.indexOf('\0') >= 0) {
            return Optional.empty();
        }
        String body = text.endsWith("\n") ? text.substring(0, text.length() - 1) : text;
        return Optional.of(List.of(body.split("\n", -1)));
    }
}
