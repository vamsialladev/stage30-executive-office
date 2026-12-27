package com.meridian.loyalty.modern;

import java.util.concurrent.locks.ReentrantLock;
import java.util.function.Supplier;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Runs each change in one transaction, one after the other. The advisory lock in PostgreSQL also
 * works between two copies of this program, and ends with the transaction.
 */
@Component
public class OneAtATime {

    private static final long LOCK_KEY = 2_600_001L;

    private final JdbcTemplate jdbc;
    private final TransactionTemplate change;
    private final TransactionTemplate look;

    /** Lets requests of this program wait here, so that they do not use up the connections. */
    private final ReentrantLock queue = new ReentrantLock(true);

    OneAtATime(JdbcTemplate jdbc, PlatformTransactionManager transactions) {
        this.jdbc = jdbc;
        this.change = new TransactionTemplate(transactions);
        this.look = new TransactionTemplate(transactions);
        this.look.setReadOnly(true);
        this.look.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
    }

    public <T> T change(Supplier<T> work) {
        queue.lock();
        try {
            return change.execute(status -> {
                jdbc.query("SELECT pg_advisory_xact_lock(?)", row -> { }, LOCK_KEY);
                return work.get();
            });
        } finally {
            queue.unlock();
        }
    }

    /** Several queries that all see the same moment. Does not wait for a change. */
    public <T> T look(Supplier<T> work) {
        return look.execute(status -> work.get());
    }
}
