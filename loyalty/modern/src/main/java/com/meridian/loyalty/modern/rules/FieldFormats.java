package com.meridian.loyalty.modern.rules;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.DateTimeException;
import java.time.LocalDate;
import java.time.LocalTime;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** The accepted forms of the fields, and the earning formula. Whole numbers and exact decimals only. */
public final class FieldFormats {

    private static final Pattern MEMBER = Pattern.compile("MC-[0-9]{6}");
    private static final Pattern AMOUNT = Pattern.compile("-?[0-9]{1,9}(\\.[0-9]{1,2})?");
    private static final Pattern POINTS = Pattern.compile("-?[0-9]{1,9}(\\.[0-9]+)?");
    private static final Pattern DATE = Pattern.compile("([0-9]{4})-([0-9]{2})-([0-9]{2})");
    private static final Pattern TIME = Pattern.compile("([0-9]{2}):([0-9]{2}):([0-9]{2})");
    private static final int DATE_LENGTH = 10;
    private static final int TIME_LENGTH = 8;
    private static final BigDecimal MILLION = BigDecimal.valueOf(1_000_000);

    private FieldFormats() {
    }

    static boolean isMemberNumber(String text) {
        return MEMBER.matcher(text).matches();
    }

    static boolean isAmount(String text) {
        return AMOUNT.matcher(text).matches();
    }

    /** Whole or with a fraction. */
    static boolean isPointsNumber(String text) {
        return POINTS.matcher(text).matches();
    }

    static long cents(String amount) {
        return new BigDecimal(amount).movePointRight(2).longValueExact();
    }

    /** Cents times rate, divided by a million, rounded once. */
    static long earnedPoints(long cents, Level level, RoundingMode rounding) {
        return BigDecimal.valueOf(cents).multiply(BigDecimal.valueOf(level.rate()))
                .divide(MILLION, 0, rounding).longValueExact();
    }

    /** A real date, YYYY-MM-DD, years 0001 to 9999. */
    public static Optional<LocalDate> date(String text) {
        Matcher parts = DATE.matcher(text);
        if (!parts.matches() || parts.group(1).equals("0000")) {
            return Optional.empty();
        }
        try {
            return Optional.of(LocalDate.of(Integer.parseInt(parts.group(1)),
                    Integer.parseInt(parts.group(2)), Integer.parseInt(parts.group(3))));
        } catch (DateTimeException notReal) {
            return Optional.empty();
        }
    }

    /** A real date and a real time, YYYY-MM-DDTHH:MM:SSZ. */
    static boolean isEventTime(String text) {
        return text.length() == DATE_LENGTH + 1 + TIME_LENGTH + 1
                && text.charAt(DATE_LENGTH) == 'T'
                && text.endsWith("Z")
                && date(text.substring(0, DATE_LENGTH)).isPresent()
                && isTime(text.substring(DATE_LENGTH + 1, DATE_LENGTH + 1 + TIME_LENGTH));
    }

    private static boolean isTime(String text) {
        Matcher parts = TIME.matcher(text);
        if (!parts.matches()) {
            return false;
        }
        try {
            LocalTime.of(Integer.parseInt(parts.group(1)), Integer.parseInt(parts.group(2)),
                    Integer.parseInt(parts.group(3)));
            return true;
        } catch (DateTimeException notReal) {
            return false;
        }
    }
}
