package com.meridian.loyalty.legacy;

/** Why a whole run was refused. The name is the text on standard error. */
enum Refusal {
    /** Not in the contract: a disk or permission problem while writing. See NOTES.md. */
    IO_ERROR(1),
    BAD_FILE(2),
    DIRECTORY_UNAVAILABLE(3),
    USAGE(4),
    BAD_STATE(5);

    private final int exitCode;

    Refusal(int exitCode) {
        this.exitCode = exitCode;
    }

    int exitCode() {
        return exitCode;
    }
}
