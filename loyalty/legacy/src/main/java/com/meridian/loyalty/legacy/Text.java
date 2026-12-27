package com.meridian.loyalty.legacy;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/** The text rules shared by the batch file and the state file. */
final class Text {

    /** Order by UTF-8 bytes. String.compareTo differs for characters outside the basic plane. */
    static final Comparator<String> BYTE_ORDER = new Comparator<String>() {
        @Override
        public int compare(String left, String right) {
            byte[] a = left.getBytes(StandardCharsets.UTF_8);
            byte[] b = right.getBytes(StandardCharsets.UTF_8);
            int shorter = Math.min(a.length, b.length);
            for (int i = 0; i < shorter; i++) {
                int difference = (a[i] & 0xff) - (b[i] & 0xff);
                if (difference != 0) {
                    return difference;
                }
            }
            return a.length - b.length;
        }
    };

    private Text() {
    }

    /** Strict UTF-8 without a carriage return or a zero character. Returns null if it is not. */
    static String decode(byte[] bytes) {
        String text;
        try {
            text = StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(bytes))
                    .toString();
        } catch (CharacterCodingException e) {
            return null;
        }
        if (text.indexOf('\r') >= 0 || text.indexOf('\0') >= 0) {
            return null;
        }
        return text;
    }

    /** Lines end with a line feed. The last one may leave it out. */
    static List<String> lines(String text) {
        List<String> lines = new ArrayList<String>();
        int start = 0;
        while (start < text.length()) {
            int end = text.indexOf('\n', start);
            if (end < 0) {
                end = text.length();
            }
            lines.add(text.substring(start, end));
            start = end + 1;
        }
        return lines;
    }

    /** Only the comma separates. Empty fields at the end count. */
    static String[] fields(String line) {
        return line.split(",", -1);
    }
}
