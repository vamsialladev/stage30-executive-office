package com.meridian.loyalty.modern;

import java.nio.file.Path;

import com.meridian.loyalty.modern.directory.MemberDirectory;
import com.meridian.loyalty.modern.directory.MockRecordedDirectory;
import com.meridian.loyalty.modern.events.MockBroker;
import com.zaxxer.hikari.HikariDataSource;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.DependsOn;

/**
 * Reads the settings from the environment. A setting without a default that is missing stops the
 * program at the start.
 */
@Configuration(proxyBeanMethods = false)
class Settings {

    private static final int SECONDS_TO_GET_A_CONNECTION = 3;
    private static final int SECONDS_TO_WAIT_FOR_AN_ANSWER = 30;

    /** Comes after the other settings, so that a wrong one stops the program before any change. */
    @Bean
    @DependsOn({"drills", "memberDirectory", "mockBroker"})
    HikariDataSource dataSource(@Value("${DB_URL}") String url,
                                @Value("${DB_USER}") String user,
                                @Value("${DB_PASSWORD}") String password) {
        // Check every connection before use. The pool normally trusts one that was used just now,
        // and a request would then wait long for a database that does not answer.
        System.setProperty("com.zaxxer.hikari.aliveBypassWindowMs", "0");
        HikariDataSource pool = new HikariDataSource();
        pool.setJdbcUrl(url);
        pool.setUsername(user);
        pool.setPassword(password);
        pool.setMaximumPoolSize(10);
        pool.setConnectionTimeout(SECONDS_TO_GET_A_CONNECTION * 1000L);
        pool.setValidationTimeout(1000);
        pool.addDataSourceProperty("connectTimeout", String.valueOf(SECONDS_TO_GET_A_CONNECTION));
        pool.addDataSourceProperty("socketTimeout", String.valueOf(SECONDS_TO_WAIT_FOR_AN_ANSWER));
        pool.addDataSourceProperty("reWriteBatchedInserts", "true");
        // Database error details can hold record contents, which must not reach a log.
        pool.addDataSourceProperty("logServerErrorDetail", "false");
        return pool;
    }

    @Bean
    Drills drills(@Value("${LOYALTY_DRILL:}") String name) {
        return new Drills(name);
    }

    @Bean
    MemberDirectory memberDirectory(@Value("${LOYALTY_DIRECTORY}") Path folder) {
        return new MockRecordedDirectory(folder);
    }

    @Bean
    MockBroker mockBroker(@Value("${LOYALTY_BROKER}") Path folder) {
        return new MockBroker(folder);
    }
}
