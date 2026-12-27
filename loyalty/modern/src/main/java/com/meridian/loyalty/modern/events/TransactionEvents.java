package com.meridian.loyalty.modern.events;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import com.meridian.loyalty.modern.Json;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.rules.TextLines;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;

/**
 * Reads a file of loyalty.transaction events, one JSON object for each line. The result is the same
 * record lines that a batch file gives, so everything after this step is shared.
 */
public final class TransactionEvents {

    private static final String TYPE = "loyalty.transaction";
    private static final BigInteger VERSION = BigInteger.ONE;
    private static final List<String> FIELDS = List.of("txn_id", "type", "member_id", "amount",
            "currency", "points", "event_time", "reverses_txn_id");
    private static final String NOT_ALLOWED_IN_A_FIELD = ",\"\n\r\0";

    private TransactionEvents() {
    }

    public static List<String> read(byte[] file) {
        List<String> lines = TextLines.of(file).orElseThrow(TransactionEvents::badFile);
        List<String> records = new ArrayList<>();
        for (String line : lines) {
            records.add(recordOf(line));
        }
        return records;
    }

    private static String recordOf(String line) {
        JsonNode event = parse(line);
        JsonNode type = event.get("event_type");
        JsonNode version = event.get("schema_version");
        if (type == null || !type.isString() || version == null) {
            throw badFile();
        }
        if (!type.stringValue().equals(TYPE) || !version.isIntegralNumber()
                || !version.bigIntegerValue().equals(VERSION)) {
            throw new Refusal(Refusal.Code.UNKNOWN_EVENT_VERSION,
                    "An event has a type or version that this service does not know.");
        }
        JsonNode id = event.get("event_id");
        JsonNode record = event.get("record");
        if (id == null || !id.isString() || record == null || !record.isObject()
                || record.size() != FIELDS.size()) {
            throw badFile();
        }
        return String.join(",", FIELDS.stream().map(name -> text(record.get(name))).toList());
    }

    private static JsonNode parse(String line) {
        try {
            JsonNode event = Json.read(line);
            if (event.isObject()) {
                return event;
            }
        } catch (JacksonException unreadable) {
            // Refused below. The message of the parser would repeat the content.
        }
        throw badFile();
    }

    private static String text(JsonNode field) {
        if (field == null || !field.isString()) {
            throw badFile();
        }
        String text = field.stringValue();
        boolean notAllowed = text.chars().anyMatch(c -> NOT_ALLOWED_IN_A_FIELD.indexOf(c) >= 0);
        // JSON can spell half a character pair, which no UTF-8 file can hold.
        if (notAllowed || !StandardCharsets.UTF_8.newEncoder().canEncode(text)) {
            throw badFile();
        }
        return text;
    }

    private static Refusal badFile() {
        return new Refusal(Refusal.Code.BAD_FILE, "The file of events is not in the agreed format.");
    }
}
