package com.meridian.loyalty.modern.web;

import java.sql.SQLException;
import java.sql.SQLTransientConnectionException;
import java.util.LinkedHashMap;
import java.util.Map;

import com.meridian.loyalty.modern.Refusal;
import jakarta.servlet.RequestDispatcher;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.webmvc.error.ErrorController;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.TransactionSystemException;
import org.springframework.web.ErrorResponse;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/** Turns every failure into the one JSON form. No answer holds a stack trace. */
@RestController
@RestControllerAdvice
class Errors implements ErrorController {

    private static final Logger LOG = LoggerFactory.getLogger(Errors.class);

    @ExceptionHandler
    ResponseEntity<byte[]> refused(Refusal refusal) {
        LOG.info("Refused: {}", refusal.code());
        return error(refusal.code().httpStatus(), refusal.code().name(), refusal.getMessage());
    }

    @ExceptionHandler
    ResponseEntity<byte[]> failed(Exception failure) {
        if (failure instanceof ErrorResponse known) {
            ResponseEntity<byte[]> answer = ofStatus(known.getStatusCode());
            HttpHeaders headers = new HttpHeaders();
            headers.putAll(known.getHeaders());
            headers.setContentType(answer.getHeaders().getContentType());
            return new ResponseEntity<>(answer.getBody(), headers, answer.getStatusCode());
        }
        // Messages can hold record contents, so only the kinds of failure are logged.
        if (isDatabaseUnavailable(failure)) {
            LOG.warn("Database unavailable: {}", kinds(failure));
            return refused(new Refusal(Refusal.Code.DATABASE_UNAVAILABLE,
                    "The database does not answer. The same request can be sent again."));
        }
        LOG.error("Unexpected failure: {} at {}", kinds(failure), failure.getStackTrace()[0]);
        return error(500, "INTERNAL_ERROR", "Something failed inside the service.");
    }

    /** Failures that never reach a controller. */
    @RequestMapping("/error")
    ResponseEntity<byte[]> outside(HttpServletRequest request) {
        Object status = request.getAttribute(RequestDispatcher.ERROR_STATUS_CODE);
        return ofStatus(HttpStatusCode.valueOf(status instanceof Integer code ? code : 404));
    }

    static ResponseEntity<byte[]> ofStatus(HttpStatusCode status) {
        return switch (status.value()) {
            case 404 -> error(404, "NOT_FOUND", "There is nothing at this path.");
            case 405 -> error(405, "METHOD_NOT_ALLOWED", "This path does not take this method.");
            default -> status.is4xxClientError()
                    ? error(status.value(), "BAD_REQUEST", "The request cannot be read.")
                    : error(status.value(), "INTERNAL_ERROR",
                            "Something failed inside the service.");
        };
    }

    private static ResponseEntity<byte[]> error(int status, String code, String message) {
        Map<String, Object> error = new LinkedHashMap<>();
        error.put("code", code);
        error.put("message", message);
        return Answers.json(status, Map.of("error", error));
    }

    private static boolean isDatabaseUnavailable(Throwable failure) {
        for (Throwable cause = failure; cause != null; cause = cause.getCause()) {
            if (cause instanceof SQLTransientConnectionException
                    || cause instanceof SQLException sql && isUnavailable(sql.getSQLState())) {
                return true;
            }
            // A lost connection also breaks the rollback, which then hides the first failure.
            if (cause instanceof TransactionSystemException rollback
                    && isDatabaseUnavailable(rollback.getApplicationException())) {
                return true;
            }
        }
        return false;
    }

    /** 08: no connection. 57P: the server stops or starts. 53300: too many connections. */
    private static boolean isUnavailable(String sqlState) {
        return sqlState != null && (sqlState.startsWith("08") || sqlState.startsWith("57P")
                || sqlState.equals("53300"));
    }

    private static String kinds(Throwable failure) {
        StringBuilder kinds = new StringBuilder();
        for (Throwable cause = failure; cause != null; cause = cause.getCause()) {
            kinds.append(kinds.isEmpty() ? "" : " < ").append(cause.getClass().getSimpleName());
            if (cause instanceof SQLException sql) {
                kinds.append('(').append(sql.getSQLState()).append(')');
            }
        }
        return kinds.toString();
    }
}
