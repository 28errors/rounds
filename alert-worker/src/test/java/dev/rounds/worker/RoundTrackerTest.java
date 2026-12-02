package dev.rounds.worker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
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
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RoundTrackerTest {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final Instant DUE = Instant.parse("2026-03-01T10:00:00Z");
    private static final Instant DEADLINE = DUE.plus(Duration.ofMinutes(5));

    private static final String STARTED = """
            {"round_id":"r1","route_id":"rt1","site_id":"s1","guard_id":"g1",
             "interval_minutes":60,"grace_minutes":5,"due_at":"2026-03-01T10:00:00+00:00",
             "checkpoints":[{"id":"c1","position":1},{"id":"c2","position":2}]}
            """;

    private final MutableClock clock = new MutableClock(DUE);
    private RoundTracker tracker;

    @BeforeEach
    void setUp() {
        tracker = new RoundTracker();
    }

    @Test
    void notOverdueBeforeDeadline() {
        tracker.onStarted(json(STARTED));

        assertTrue(tracker.checkDeadlines(DEADLINE.minusSeconds(1)).isEmpty());
    }

    @Test
    void overdueFiresOnceAtDeadline() {
        tracker.onStarted(json(STARTED));

        List<RoundTracker.MissedResult> missed = tracker.checkDeadlines(DEADLINE);

        assertEquals(1, missed.size());
        assertEquals("r1", missed.get(0).roundId());
        assertEquals("g1", missed.get(0).guardId());
        assertEquals("overdue", missed.get(0).cause());
        assertEquals(List.of("c1", "c2"), missed.get(0).missing());
        assertTrue(tracker.checkDeadlines(DEADLINE.plusSeconds(60)).isEmpty());
    }

    @Test
    void scannedCheckpointIsNotListedAsMissing() {
        tracker.onStarted(json(STARTED));
        tracker.onScan(scan("c1"));

        List<RoundTracker.MissedResult> missed = tracker.checkDeadlines(clock.instant().plus(Duration.ofMinutes(5)));

        assertEquals(List.of("c2"), missed.get(0).missing());
    }

    @Test
    void completedWithEveryCheckpointScannedIsClean() {
        tracker.onStarted(json(STARTED));
        tracker.onScan(scan("c1"));
        tracker.onScan(scan("c2"));

        assertNull(tracker.onCompleted(json("""
                {"round_id":"r1","route_id":"rt1","guard_id":"g1","completed_at":"2026-03-01T10:04:00+00:00"}
                """)));
        assertTrue(tracker.checkDeadlines(DEADLINE.plusSeconds(600)).isEmpty());
    }

    @Test
    void completedWithUnscannedCheckpointReportsSkipped() {
        tracker.onStarted(json(STARTED));
        tracker.onScan(scan("c1"));

        RoundTracker.MissedResult missed = tracker.onCompleted(json("""
                {"round_id":"r1","route_id":"rt1","guard_id":"g1","completed_at":"2026-03-01T10:04:00+00:00"}
                """));

        assertEquals("skipped_checkpoints", missed.cause());
        assertEquals(List.of("c2"), missed.missing());
    }

    @Test
    void completedRoundNeverReportsOverdue() {
        tracker.onStarted(json(STARTED));
        tracker.onScan(scan("c1"));
        tracker.onCompleted(json("""
                {"round_id":"r1","route_id":"rt1","guard_id":"g1","completed_at":"2026-03-01T10:04:00+00:00"}
                """));

        assertTrue(tracker.checkDeadlines(DEADLINE.plusSeconds(60)).isEmpty());
    }

    @Test
    void completedAfterOverdueReportsNothing() {
        tracker.onStarted(json(STARTED));
        tracker.checkDeadlines(DEADLINE);

        assertNull(tracker.onCompleted(json("""
                {"round_id":"r1","route_id":"rt1","guard_id":"g1","completed_at":"2026-03-01T10:20:00+00:00"}
                """)));
    }

    private static JsonNode scan(String checkpointId) {
        return json("{\"scan_id\":\"s-" + checkpointId + "\",\"round_id\":\"r1\",\"checkpoint_id\":\""
                + checkpointId + "\",\"guard_id\":\"g1\",\"scanned_at\":\"2026-03-01T10:01:00+00:00\",\"flags\":[]}");
    }

    private static JsonNode json(String value) {
        try {
            return MAPPER.readTree(value);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static final class MutableClock extends Clock {
        private Instant instant;

        MutableClock(Instant instant) {
            this.instant = instant;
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
