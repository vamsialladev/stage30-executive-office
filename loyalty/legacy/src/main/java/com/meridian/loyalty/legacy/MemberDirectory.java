package com.meridian.loyalty.legacy;

import java.io.IOException;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Pattern;
import org.w3c.dom.Element;

/** Asks the MOCK member directory for levels. Each member is asked for once in a run. */
final class MemberDirectory {
    private static final Pattern MEMBER_NUMBER = Pattern.compile("MC-[0-9]{6}");
    private static final String MEMBER_NOT_FOUND = "MEMBER_NOT_FOUND";

    private final MockDirectoryTransport transport;
    private final Map<String, Level> answers = new HashMap<String, Level>();

    MemberDirectory(MockDirectoryTransport transport) {
        this.transport = transport;
    }

    static boolean isMemberNumber(String text) {
        return MEMBER_NUMBER.matcher(text).matches();
    }

    /** The member's level, or null if there is no such member. */
    Level levelOf(String memberId) throws RefusedException {
        if (!isMemberNumber(memberId)) {
            return null;
        }
        if (!answers.containsKey(memberId)) {
            try {
                answers.put(memberId, ask(memberId));
            } catch (IOException e) {
                throw new RefusedException(Refusal.DIRECTORY_UNAVAILABLE, e);
            }
        }
        return answers.get(memberId);
    }

    private Level ask(String memberId) throws IOException {
        Element body = SoapMessages.body(transport.send(SoapMessages.memberRequest(memberId)));
        Element fault = SoapMessages.fault(body);
        if (fault != null) {
            if (SoapMessages.faultText(fault).equals(MEMBER_NOT_FOUND)) {
                return null;
            }
            throw new IOException("the MOCK directory answered with another fault");
        }
        if (!SoapMessages.value(body, "memberId").equals(memberId)) {
            throw new IOException("the MOCK directory answered for another member");
        }
        Level level = Level.named(SoapMessages.value(body, "level"));
        if (level == null) {
            throw new IOException("the MOCK directory answered with an unknown level");
        }
        return level;
    }
}
