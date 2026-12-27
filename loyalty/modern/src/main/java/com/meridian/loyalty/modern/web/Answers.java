package com.meridian.loyalty.modern.web;

import java.nio.charset.StandardCharsets;
import java.util.Map;

import com.meridian.loyalty.modern.Json;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

/** Builds the answers. Bodies are finished bytes, so the Accept header changes nothing. */
final class Answers {

    static final MediaType CSV = MediaType.parseMediaType("text/csv");

    private Answers() {
    }

    static ResponseEntity<byte[]> json(int status, Map<String, Object> body) {
        return ResponseEntity.status(status).contentType(MediaType.APPLICATION_JSON)
                .body(Json.bytes(body));
    }

    static ResponseEntity<byte[]> csv(String text) {
        return ResponseEntity.ok().contentType(CSV).body(text.getBytes(StandardCharsets.UTF_8));
    }
}
