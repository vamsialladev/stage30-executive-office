package com.meridian.loyalty.modern.web;

import java.io.IOException;
import java.util.regex.Pattern;

import com.meridian.loyalty.modern.Refusal;
import jakarta.servlet.http.HttpServletRequest;

/** Reads the key and the body of a request. */
final class Requests {

    static final int MAX_BODY_BYTES = 5 * 1024 * 1024;

    private static final Pattern KEY = Pattern.compile("[A-Za-z0-9._-]{1,80}");

    private Requests() {
    }

    static String idempotencyKey(HttpServletRequest request) {
        String key = request.getHeader("Idempotency-Key");
        if (key == null || !KEY.matcher(key).matches()) {
            throw new Refusal(Refusal.Code.MISSING_KEY, "The header Idempotency-Key is needed:"
                    + " 1 to 80 letters, digits, '.', '_' or '-'.");
        }
        return key;
    }

    static byte[] body(HttpServletRequest request) throws IOException {
        byte[] body = request.getInputStream().readNBytes(MAX_BODY_BYTES + 1);
        if (body.length > MAX_BODY_BYTES) {
            throw new Refusal(Refusal.Code.TOO_LARGE, "The body is larger than 5 MB.");
        }
        return body;
    }
}
