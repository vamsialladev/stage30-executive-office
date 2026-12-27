package com.meridian.loyalty.legacy;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.util.regex.Pattern;

/** Reads the two date forms of the contract. Years are 0001 to 9999. */
final class Dates {
    private static final Pattern DATE = Pattern.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}");
    private static final Pattern TIME =
            Pattern.compile("T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z");
    private static final int DATE_LENGTH = 10;
    private static final int MONTH_LENGTH = 7;

    private Dates() {
    }

    /** A real date as YYYY-MM-DD, or null. */
    static LocalDate date(String text) {
        if (!DATE.matcher(text).matches()) {
            return null;
        }
        int year = Integer.parseInt(text.substring(0, 4));
        if (year == 0) {
            return null;
        }
        try {
            return LocalDate.of(year, Integer.parseInt(text.substring(5, 7)),
                    Integer.parseInt(text.substring(8, 10)));
        } catch (DateTimeException e) {
            return null;
        }
    }

    /** The UTC date of a real time as YYYY-MM-DDTHH:MM:SSZ, or null. */
    static LocalDate dateOfTime(String text) {
        if (text.length() <= DATE_LENGTH
                || !TIME.matcher(text.substring(DATE_LENGTH)).matches()) {
            return null;
        }
        return date(text.substring(0, DATE_LENGTH));
    }

    /** The month, YYYY-MM, of a date as YYYY-MM-DD. */
    static String monthOf(String date) {
        return date.substring(0, MONTH_LENGTH);
    }
}
