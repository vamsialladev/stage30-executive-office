package com.meridian.loyalty.modern.directory;

import java.util.Optional;

import com.meridian.loyalty.modern.rules.Level;

/**
 * The member directory of another team. Both methods refuse with DIRECTORY_UNAVAILABLE if it does
 * not answer as agreed.
 */
public interface MemberDirectory {

    void requireAvailable();

    /** Empty if the directory does not know the member. */
    Optional<Level> levelOf(String memberId);
}
