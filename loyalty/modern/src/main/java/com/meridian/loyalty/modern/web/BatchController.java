package com.meridian.loyalty.modern.web;

import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.ledger.BatchService;
import com.meridian.loyalty.modern.ledger.BatchService.Answer;
import com.meridian.loyalty.modern.ledger.Summary;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/** Batches, from a file or from events. */
@RestController
class BatchController {

    private final BatchService batches;

    BatchController(BatchService batches) {
        this.batches = batches;
    }

    @PostMapping("/v1/batches")
    ResponseEntity<byte[]> postFile(HttpServletRequest request) throws IOException {
        String key = Requests.idempotencyKey(request);
        return answer(key, batches.takeFile(key, Requests.body(request)));
    }

    @PostMapping("/v1/events")
    ResponseEntity<byte[]> postEvents(HttpServletRequest request) throws IOException {
        String key = Requests.idempotencyKey(request);
        return answer(key, batches.takeEvents(key, Requests.body(request)));
    }

    private static ResponseEntity<byte[]> answer(String key, Answer answer) {
        return Answers.json(answer.isNew() ? 201 : 200, body(key, answer.summary()));
    }

    private static Map<String, Object> body(String id, Summary summary) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("batch_id", id);
        body.putAll(summary.figures());
        return body;
    }

    @GetMapping("/v1/batches/{id}")
    ResponseEntity<byte[]> batch(@PathVariable String id) {
        Map<String, Object> body = body(id, batches.summary(id).orElseThrow(this::noBatch));
        body.put("rejected_records", batches.rejected(id).stream().map(this::rejected).toList());
        return Answers.json(200, body);
    }

    private Map<String, Object> rejected(BatchService.RejectedRecord record) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("line", record.line());
        body.put("txn_id", record.txnId());
        body.put("reason", record.reason());
        return body;
    }

    @GetMapping("/v1/batches/{id}/files/{name}")
    ResponseEntity<byte[]> file(@PathVariable String id, @PathVariable String name) {
        byte[] content = batches.file(id, name).orElseThrow(this::noBatch);
        MediaType type = name.endsWith(".json") ? MediaType.APPLICATION_JSON : Answers.CSV;
        return ResponseEntity.ok().contentType(type).body(content);
    }

    private Refusal noBatch() {
        return new Refusal(Refusal.Code.NOT_FOUND, "There is no such batch or file.");
    }
}
