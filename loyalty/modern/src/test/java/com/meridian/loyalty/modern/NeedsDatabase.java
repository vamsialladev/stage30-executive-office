package com.meridian.loyalty.modern;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

/** Marks the tests against a real PostgreSQL. */
@Target(ElementType.TYPE)
@Retention(RetentionPolicy.RUNTIME)
@EnabledIfEnvironmentVariable(named = "TEST_DB_URL", matches = ".+", disabledReason =
        "SKIPPED: no database. Set TEST_DB_URL, TEST_DB_USER and TEST_DB_PASSWORD to run it.")
@interface NeedsDatabase {
}
