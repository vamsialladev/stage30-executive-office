package com.meridian.loyalty.modern.rules;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.charset.StandardCharsets;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.Refusal;
import com.meridian.loyalty.modern.events.TransactionEvents;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class FileFormatsTest {

    private static final String RECORD = "{\"txn_id\":\"A\",\"type\":\"EARN\",\"member_id\":"
            + "\"MC-000001\",\"amount\":\"1.00\",\"currency\":\"USD\",\"points\":\"\","
            + "\"event_time\":\"2027-01-04T09:00:00Z\",\"reverses_txn_id\":\"\"}";
    private static final String EVENT = "{\"event_type\":\"loyalty.transaction\","
            + "\"schema_version\":1,\"event_id\":\"E-1\",\"record\":" + RECORD + "}";

    private static byte[] utf8(String text) {
        return text.getBytes(StandardCharsets.UTF_8);
    }

    @Test
    void theLastLineFeedMayBeLeftOut() {
        assertThat(BatchFile.read(utf8(BatchFile.HEADER))).isEmpty();
        assertThat(BatchFile.read(utf8(BatchFile.HEADER + "\n"))).isEmpty();
        assertThat(BatchFile.read(utf8(BatchFile.HEADER + "\na"))).containsExactly("a");
        assertThat(BatchFile.read(utf8(BatchFile.HEADER + "\na\n"))).containsExactly("a");
        assertThat(BatchFile.read(utf8(BatchFile.HEADER + "\n\n\n"))).containsExactly("", "");
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "\n", "a,b\n", "\uFEFF" + BatchFile.HEADER + "\n",
            BatchFile.HEADER + "\r\n", BatchFile.HEADER + "\na\rb\n", BatchFile.HEADER + "\na\0\n",
            BatchFile.HEADER + " \n", "\n" + BatchFile.HEADER})
    void refusedBatchFiles(String file) {
        assertThatThrownBy(() -> BatchFile.read(utf8(file)))
                .isInstanceOfSatisfying(Refusal.class,
                        refusal -> assertThat(refusal.code()).isEqualTo(Refusal.Code.BAD_FILE));
    }

    @Test
    void invalidUtf8IsRefused() {
        byte[] file = (BatchFile.HEADER + "\n\u00e9\n").getBytes(StandardCharsets.ISO_8859_1);
        assertThatThrownBy(() -> BatchFile.read(file)).isInstanceOf(Refusal.class);
    }

    @Test
    void anEventGivesTheLineOfABatchFile() {
        assertThat(TransactionEvents.read(utf8(EVENT + "\n")))
                .containsExactly("A,EARN,MC-000001,1.00,USD,,2027-01-04T09:00:00Z,");
    }

    private static void refusedEvents(String file, Refusal.Code code) {
        assertThatThrownBy(() -> TransactionEvents.read(utf8(file)))
                .isInstanceOfSatisfying(Refusal.class,
                        refusal -> assertThat(refusal.code()).as(file).isEqualTo(code));
    }

    @Test
    void refusedEventFiles() {
        for (String file : new String[] {"", "\n", EVENT + "\n\n", "[]", "x", EVENT + EVENT,
                EVENT.replace("\"event_id\":\"E-1\",", ""), EVENT.replace("\"E-1\"", "1"),
                EVENT.replace("\"schema_version\":1,", ""),
                EVENT.replace("\"currency\":\"USD\",", ""), EVENT.replace("\"1.00\"", "1.00"),
                EVENT.replace("\"points\":\"\"", "\"points\":null"),
                EVENT.replace("\"points\":\"\"", "\"points\":\"\",\"points\":\"\""),
                EVENT.replace("\"points\":\"\"", "\"points\":\"\",\"extra\":\"\""),
                EVENT.replace("\"A\"", "\"A,B\""), EVENT.replace("\"A\"", "\"A\\\"B\""),
                EVENT.replace("\"A\"", "\"A\\nB\""), EVENT.replace("\"A\"", "\"A\\rB\""),
                EVENT.replace("\"A\"", "\"A\\u0000B\""), EVENT.replace("\"A\"", "\"\\ud800\""),
                EVENT + "\r\n"}) {
            refusedEvents(file, Refusal.Code.BAD_FILE);
        }
        for (String file : new String[] {EVENT.replace(":1,", ":2,"), EVENT.replace(":1,", ":\"1\","),
                EVENT.replace("loyalty.transaction", "loyalty.other"),
                EVENT + "\n" + EVENT.replace(":1,", ":2,")}) {
            refusedEvents(file, Refusal.Code.UNKNOWN_EVENT_VERSION);
        }
    }

    @Test
    void anUnknownDrillStopsTheProgram() {
        assertThatThrownBy(() -> new Drills("half-down")).isInstanceOf(IllegalArgumentException.class);
    }
}
