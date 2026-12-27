package com.meridian.loyalty.modern.rules;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.LocalDate;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class ExpiryRuleTest {

    @ParameterizedTest
    @CsvSource({
            "2025-01-31, 2027-01-30, false", "2025-01-31, 2027-01-31, true",
            "2025-01-31, 2027-02-01, true", "2025-02-01, 2027-01-31, false",
            "2024-02-29, 2026-02-27, false", "2024-02-29, 2026-02-28, true",
            "2026-02-28, 2028-02-27, false", "2026-02-28, 2028-02-28, true",
            "2026-12-31, 2020-01-01, false", "9999-12-31, 9999-12-31, false"})
    void dueAfter24CalendarMonths(LocalDate lastActivity, LocalDate runDate, boolean due) {
        assertThat(ExpiryRule.isDue(lastActivity, runDate)).isEqualTo(due);
    }

    @Test
    void theRuleIsNot730Days() {
        // 29 February 2024 lies in between, so 24 months are 731 days.
        LocalDate lastActivity = LocalDate.of(2023, 3, 1);
        assertThat(ExpiryRule.isDue(lastActivity, lastActivity.plusDays(730))).isFalse();
        assertThat(ExpiryRule.isDue(lastActivity, lastActivity.plusDays(731))).isTrue();
    }
}
