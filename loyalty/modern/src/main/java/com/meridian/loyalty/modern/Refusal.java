package com.meridian.loyalty.modern;

/** A request that is refused as a whole. Nothing has changed after it. */
public final class Refusal extends RuntimeException {

    public enum Code {
        MISSING_KEY(400),
        NOT_FOUND(404),
        KEY_CONFLICT(409),
        ALREADY_HERE(409),
        EVENT_TIME_MISSING(409),
        TOO_LARGE(413),
        BAD_FILE(422),
        BAD_DATE(422),
        BAD_STATE(422),
        UNKNOWN_EVENT_VERSION(422),
        DIRECTORY_UNAVAILABLE(503),
        DATABASE_UNAVAILABLE(503);

        private final int httpStatus;

        Code(int httpStatus) {
            this.httpStatus = httpStatus;
        }

        public int httpStatus() {
            return httpStatus;
        }
    }

    private final Code code;

    /** The message goes to the caller. It must not hold record contents. */
    public Refusal(Code code, String message) {
        super(message);
        this.code = code;
    }

    public Code code() {
        return code;
    }
}
