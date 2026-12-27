package com.meridian.loyalty.modern;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.UUID;

/** One new database on the server of TEST_DB_URL. */
final class TestDatabase {

    static final String USER = System.getenv("TEST_DB_USER");
    static final String PASSWORD = System.getenv("TEST_DB_PASSWORD");

    private static final String SERVER = System.getenv("TEST_DB_URL");

    private final String name;

    private TestDatabase(String name) {
        this.name = name;
    }

    static TestDatabase create() {
        TestDatabase database = new TestDatabase(
                "t_" + UUID.randomUUID().toString().replace("-", ""));
        onServer("CREATE DATABASE " + database.name);
        return database;
    }

    String url() {
        return SERVER.substring(0, SERVER.lastIndexOf('/') + 1) + name;
    }

    void drop() {
        onServer("DROP DATABASE " + name + " WITH (FORCE)");
    }

    /** Ends all connections and lets no new one in. */
    void makeUnavailable() {
        onServer("ALTER DATABASE " + name + " ALLOW_CONNECTIONS false");
        onServer("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '"
                + name + "'");
    }

    void makeAvailable() {
        onServer("ALTER DATABASE " + name + " ALLOW_CONNECTIONS true");
    }

    void execute(String sql) throws SQLException {
        run(url(), sql);
    }

    long number(String sql) {
        return Long.parseLong(text(sql));
    }

    String text(String sql) {
        try (Connection connection = DriverManager.getConnection(url(), USER, PASSWORD);
             Statement statement = connection.createStatement();
             ResultSet result = statement.executeQuery(sql)) {
            result.next();
            return result.getString(1);
        } catch (SQLException failed) {
            throw new AssertionError(failed);
        }
    }

    private static void onServer(String sql) {
        try {
            run(SERVER, sql);
        } catch (SQLException failed) {
            throw new AssertionError(failed);
        }
    }

    private static void run(String url, String sql) throws SQLException {
        try (Connection connection = DriverManager.getConnection(url, USER, PASSWORD);
             Statement statement = connection.createStatement()) {
            statement.execute(sql);
        }
    }
}
