package com.meridian.loyalty.modern.rules;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.charset.StandardCharsets;
import java.util.stream.Stream;

import com.meridian.loyalty.modern.Refusal;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;

class StateFileTest {

    private static final String AT = ",2027-01-04T09:00:00Z,";
    private static final String EARN = "T,A,EARN,MC-000001,124.36,USD," + AT + ",posted,124\n";
    private static final String REDEEM = "T,B,REDEEM,MC-000001,,,24" + AT + ",posted,-24\n";
    private static final String REVERSE = "T,C,REVERSE,MC-000001,,," + AT + "A,posted,-124\n";
    private static final String RUN = "R,2027-01,2027-01-31\n";
    private static final String EXPIRY = "E,2027-01,MC-000001,-124\n";

    /** The example of the contract, section 5. */
    private static final String EXAMPLE = """
            circle-state,1
            T,T-00001,EARN,MC-000001,124.36,USD,,2027-01-04T09:00:00Z,,posted,124
            T,T-00004,EARN,MC-000005,-45.00,USD,,2027-01-04T09:21:00Z,,rejected,0
            R,2027-01,2027-01-31
            E,2027-01,MC-000001,-124
            END,5
            """;

    /** With the right first line and the right END. */
    private static String state(String lines) {
        return "circle-state,1\n" + lines + "END," + (lines.lines().count() + 1) + "\n";
    }

    private static StateFile read(String text) {
        return StateFile.read(text.getBytes(StandardCharsets.UTF_8));
    }

    static Stream<String> goodStates() {
        return Stream.of(EXAMPLE, state(""), state(RUN), state(EARN + REDEEM + REVERSE),
                state(EARN + RUN + "R,2027-02,2027-02-28\n" + EXPIRY),
                state(EARN + "T,\uFFFD,x,,,,,,,rejected,0\nT,\uD83D\uDE00,x,,,,,,,rejected,0\n"));
    }

    @ParameterizedTest
    @MethodSource("goodStates")
    void readAndWrittenAgain(String text) {
        assertThat(read(text).write()).isEqualTo(text);
    }

    @Test
    void theLastLineFeedMayBeMissing() {
        assertThat(read(EXAMPLE.stripTrailing()).write()).isEqualTo(EXAMPLE);
    }

    static Stream<String> badStates() {
        return Stream.of("", "circle-state,1\n", "END,0\n", EXAMPLE.replace("state,1", "state,2"),
                EXAMPLE.replace("END,5", "END,4"), EXAMPLE.replace("END,5", "END,05"),
                EXAMPLE.replace("END,5\n", ""), EXAMPLE + "\n", EXAMPLE + "END,6\n",
                EXAMPLE.replace("\n", "\r\n"), state("\n"), state("X,1\n"), state(EARN + EARN),
                state(REDEEM + EARN), state(RUN + EARN), state(RUN + RUN),
                state(EARN + RUN + EXPIRY + EXPIRY), state(EARN + EXPIRY), state(RUN + EXPIRY),
                state(EARN + RUN + EXPIRY.replace("-124", "0")),
                state(EARN + RUN + EXPIRY.replace("-124", "124")),
                state("R,2027-01,2027-02-01\n"), state("R,2027-02,2027-02-30\n"),
                state(EARN.replace("posted", "waiting")), state(EARN.replace(",124\n", ",x\n")),
                state(EARN.replace(",124\n", ",0124\n")), state(EARN.replace(",124\n", ",-124\n")),
                state(EARN.replace("T,A,", "T,,")), state(EARN.replace(",124\n", ",124,\n")),
                state(EARN.replace("posted", "rejected")),
                state(EARN.replace("MC-000001", "MC-1")), state(EARN.replace("EARN", "GIFT")),
                state(EARN.replace("2027-01-04", "2027-02-30")),
                state(REDEEM.replace(",-24\n", ",-25\n")), state(REVERSE),
                state(EARN + REVERSE.replace("-124", "-100")),
                state(EARN + REVERSE.replace("MC-000001", "MC-000002")),
                state(EARN + REVERSE + REVERSE.replace("T,C", "T,D")));
    }

    @ParameterizedTest
    @MethodSource("badStates")
    void refused(String text) {
        assertThatThrownBy(() -> read(text)).isInstanceOfSatisfying(Refusal.class,
                refusal -> assertThat(refusal.code()).isEqualTo(Refusal.Code.BAD_STATE));
    }
}
