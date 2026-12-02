package dev.rounds.worker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.rounds.worker.escalate.EscalationEngine;
import dev.rounds.worker.notify.Notifier;
import dev.rounds.worker.stream.StreamConsumer;
import dev.rounds.worker.stream.StreamEvents;
import dev.rounds.worker.track.RoundTracker;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class StreamConsumerTest {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final Instant T0 = Instant.parse("2026-03-01T10:00:00Z");

    private static final String STARTED = """
            {"round_id":"r1","route_id":"rt1","site_id":"s1","guard_id":"g1",
             "interval_minutes":60,"grace_minutes":5,"due_at":"2026-03-01T10:00:00+00:00",
             "checkpoints":[{"id":"c1","position":1},{"id":"c2","position":2}]}
            """;
    private static final String COMPLETED = """
            {"round_id":"r1","route_id":"rt1","guard_id":"g1","completed_at":"2026-03-01T10:04:00+00:00"}
            """;
    private static final String SCANNED_C1 = """
            {"scan_id":"s1","round_id":"r1","checkpoint_id":"c1","guard_id":"g1",
             "scanned_at":"2026-03-01T10:01:00+00:00","flags":[]}
            """;

    private final MutableClock clock = new MutableClock(T0);
    private final FakeStreams streams = new FakeStreams();
    private final List<String> missedPayloads = new ArrayList<>();

    private StreamConsumer consumer;

    @BeforeEach
    void setUp() {
        EscalationEngine engine = new EscalationEngine(clock, new SilentNotifier(), key -> true,
                role -> List.of(), 60, 120);
        consumer = new StreamConsumer(streams, new RoundTracker(), engine, missedPayloads::add, MAPPER, clock,
                "worker-test");
    }

    @Test
    void startedEntryIsDispatchedToTracker() {
        streams.next.add(entry("1-1", "round.started", STARTED));

        consumer.pollOnce();
        clock.advance(Duration.ofMinutes(5));
        consumer.tick();

        assertEquals(List.of("1-1"), streams.acked);
        assertEquals(1, missedPayloads.size());
        assertEquals("r1", json(missedPayloads.get(0)).path("round_id").asText());
        assertEquals("overdue", json(missedPayloads.get(0)).path("cause").asText());
    }

    @Test
    void duplicateEntryIsAckedWithoutDispatch() {
        streams.seen.add("seen:1-1");
        streams.next.add(entry("1-1", "round.started", STARTED));

        consumer.pollOnce();
        clock.advance(Duration.ofMinutes(5));
        consumer.tick();

        assertEquals(List.of("1-1"), streams.acked);
        assertTrue(missedPayloads.isEmpty());
    }

    @Test
    void pendingEntriesAreRecoveredExactlyOnce() {
        streams.pending.add(entry("2-2", "round.started", STARTED));

        consumer.recoverPending();
        consumer.recoverPending();

        assertEquals(List.of("2-2"), streams.acked);
    }

    @Test
    void completedWithMissingCheckpointPublishesMissedEvent() {
        streams.next.add(entry("1-1", "round.started", STARTED));
        streams.next.add(entry("2-2", "checkpoint.scanned", SCANNED_C1));
        streams.next.add(entry("3-3", "round.completed", COMPLETED));

        consumer.pollOnce();

        assertEquals(1, missedPayloads.size());
        JsonNode payload = json(missedPayloads.get(0));
        assertEquals("skipped_checkpoints", payload.path("cause").asText());
        assertEquals("r1", payload.path("round_id").asText());
        assertEquals("g1", payload.path("guard_id").asText());
        assertEquals("c2", payload.path("missing").get(0).asText());
        assertEquals(3, streams.acked.size());
    }

    private static StreamEvents.Entry entry(String id, String event, String payload) {
        return new StreamEvents.Entry(id, Map.of("event", event, "payload", payload, "at", T0.toString()));
    }

    private static JsonNode json(String value) {
        try {
            return MAPPER.readTree(value);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static final class SilentNotifier implements Notifier {
        @Override
        public void notify(String userId, String kind, String body, String entity, String entityId) {
        }
    }

    private final class FakeStreams implements StreamEvents {
        private final List<Entry> next = new ArrayList<>();
        private final List<Entry> pending = new ArrayList<>();
        private final List<String> acked = new ArrayList<>();
        private final Set<String> seen = new HashSet<>();

        @Override
        public List<Entry> readNext(String consumerName) {
            List<Entry> batch = new ArrayList<>(next);
            next.clear();
            return batch;
        }

        @Override
        public void ack(String id) {
            acked.add(id);
        }

        @Override
        public List<Entry> claimPending(String consumerName) {
            List<Entry> batch = new ArrayList<>(pending);
            pending.clear();
            return batch;
        }

        @Override
        public String addMissedEvent(String payloadJson) {
            missedPayloads.add(payloadJson);
            return "9-9";
        }

        @Override
        public boolean tryAcquire(String key) {
            return seen.add(key);
        }
    }

    private static final class MutableClock extends Clock {
        private Instant instant;

        MutableClock(Instant instant) {
            this.instant = instant;
        }

        void advance(Duration duration) {
            instant = instant.plus(duration);
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return instant;
        }
    }
}
