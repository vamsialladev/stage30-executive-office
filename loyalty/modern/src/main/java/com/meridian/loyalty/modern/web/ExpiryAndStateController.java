package com.meridian.loyalty.modern.web;

import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.Map;

import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.ledger.ExpiryRun;
import com.meridian.loyalty.modern.ledger.ExpiryService;
import com.meridian.loyalty.modern.ledger.StateService;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/** The monthly expiry run, and the state file. */
@RestController
class ExpiryAndStateController {

    private final ExpiryService expiry;
    private final StateService states;

    ExpiryAndStateController(ExpiryService expiry, StateService states) {
        this.expiry = expiry;
        this.states = states;
    }

    @PostMapping("/v1/expiry-runs/{date}")
    ResponseEntity<byte[]> runExpiry(@PathVariable String date) {
        ExpiryService.Answer answer = expiry.run(date);
        ExpiryRun run = answer.run();
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("month", run.month());
        body.put("run_date", run.runDate().toString());
        body.put("members", run.members());
        body.put("points", run.points());
        return Answers.json(answer.isNew() ? 201 : 200, body);
    }

    @GetMapping("/v1/expiry-runs/{month}")
    ResponseEntity<byte[]> expiryFile(@PathVariable String month) {
        return Answers.csv(expiry.file(month).orElseThrow(() -> new Refusal(
                Refusal.Code.NOT_FOUND, "There was no expiry run in this month.")));
    }

    @GetMapping("/v1/state")
    ResponseEntity<byte[]> state() {
        return Answers.csv(states.export());
    }

    @PostMapping("/v1/state")
    ResponseEntity<byte[]> takeOver(HttpServletRequest request) throws IOException {
        StateService.TakenOver taken = states.takeOver(Requests.body(request));
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("transactions", taken.transactions());
        body.put("members", taken.members());
        return Answers.json(201, body);
    }
}
