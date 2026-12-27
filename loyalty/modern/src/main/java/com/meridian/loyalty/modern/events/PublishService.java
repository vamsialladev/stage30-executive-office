package com.meridian.loyalty.modern.events;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

import com.meridian.loyalty.modern.Drills;
import com.meridian.loyalty.modern.OneAtATime;
import com.meridian.loyalty.modern.events.Outbox.WaitingEvent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/**
 * Hands waiting events to the broker, then marks them as sent. After a crash in between they are
 * handed over again: at least once, with the same event_id.
 */
@Service
public class PublishService {

    private static final Logger LOG = LoggerFactory.getLogger(PublishService.class);

    private final OneAtATime turn;
    private final Outbox outbox;
    private final MockBroker broker;
    private final Drills drills;

    PublishService(OneAtATime turn, Outbox outbox, MockBroker broker, Drills drills) {
        this.turn = turn;
        this.outbox = outbox;
        this.broker = broker;
        this.drills = drills;
    }

    /** The number of events handed over. */
    public int publish() {
        int published = turn.change(this::publishWaiting);
        LOG.info("Events handed to the MOCK broker: {}", published);
        return published;
    }

    private int publishWaiting() {
        List<WaitingEvent> waiting = outbox.waiting();
        if (waiting.isEmpty()) {
            return 0;
        }
        Map<String, List<String>> byTopic = waiting.stream().collect(Collectors.groupingBy(
                WaitingEvent::topic, LinkedHashMap::new,
                Collectors.mapping(WaitingEvent::payload, Collectors.toList())));
        byTopic.forEach(broker::append);
        drills.afterHandingToTheBroker();
        outbox.markPublished(waiting);
        return waiting.size();
    }
}
