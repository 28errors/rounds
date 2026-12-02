package dev.rounds.worker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.rounds.worker.escalate.EscalationEngine;
import dev.rounds.worker.notify.Notifier;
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
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;

class EscalationEngineTest {

    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final Instant T0 = Instant.parse("2026-03-01T10:00:00Z");
    private static final String MISSED = """
            {"round_id":"r1","guard_id":"g1","cause":"overdue","missing":["c1"],"detected_at":"2026-03-01T10:00:00Z"}
            """;
    private static final String ALARM = """
            {"alarm_id":"a1","site_id":"s1","level":"high","raised_by":"g9"}
            """;

    private final MutableClock clock = new MutableClock(T0);
    private final RecordingNotifier notifier = new RecordingNotifier();
    private final FakeDirectory directory = new FakeDirectory();
    private final Set<String> keys = new HashSet<>();

    private EscalationEngine engine;

    @BeforeEach
    void setUp() {
        directory.users.put("supervisor", List.of(new UserDirectory.User("sup-1", "Sup One", "supervisor"),
                new UserDirectory.User("sup-2", "Sup Two", "supervisor")));
        directory.users.put("admin", List.of(new UserDirectory.User("adm-1", "Adm One", "admin")));
        engine = new EscalationEngine(clock, notifier, keys::add, directory, 60, 120);
    }

    @Test
    void missedRoundNotifiesGuardImmediately() {
        engine.onRoundMissed(json(MISSED));

        assertEquals(List.of("g1:round_missed"), notifier.sent);
    }

    @Test
    void escalatesToSupervisorsThenAdminsThenStops() {
        engine.onRoundMissed(json(MISSED));

        advance(Duration.ofSeconds(60));
        engine.tick(clock.instant());
        assertEquals(List.of("g1:round_missed", "sup-1:round_missed", "sup-2:round_missed"), notifier.sent);

        advance(Duration.ofSeconds(60));
        engine.tick(clock.instant());
        assertEquals(List.of("g1:round_missed", "sup-1:round_missed", "sup-2:round_missed", "adm-1:round_missed"),
                notifier.sent);

        advance(Duration.ofSeconds(60));
        engine.tick(clock.instant());
        assertEquals(4, notifier.sent.size());
    }

    @Test
    void replayedTickDoesNotNotifyTwice() {
        engine.onRoundMissed(json(MISSED));
        advance(Duration.ofSeconds(60));
        engine.tick(clock.instant());

        engine.tick(clock.instant());
        engine.tick(clock.instant());

        assertEquals(3, notifier.sent.size());
    }

    @Test
    void secondMissedEventForTheSameRoundIsIgnored() {
        engine.onRoundMissed(json(MISSED));
        engine.onRoundMissed(json(MISSED));

        assertEquals(List.of("g1:round_missed"), notifier.sent);
    }

    @Test
    void perLevelGateBlocksNotificationsFromAnotherReplica() {
        EscalationEngine otherReplica = new EscalationEngine(clock, notifier, key -> !key.startsWith("notify:"),
                directory, 60, 120);
        otherReplica.onRoundMissed(json(MISSED));

        advance(Duration.ofSeconds(60));
        otherReplica.tick(clock.instant());
        advance(Duration.ofSeconds(60));
        otherReplica.tick(clock.instant());

        assertEquals(List.of("g1:round_missed"), notifier.sent);
    }

    @Test
    void acknowledgedAlarmStopsEscalating() {
        engine.onAlarmRaised(json(ALARM));
        assertEquals(List.of("g9:alarm_raised"), notifier.sent);

        engine.onAlarmAcked(json("{\"alarm_id\":\"a1\",\"acknowledged_by\":\"sup-1\"}"));
        advance(Duration.ofSeconds(120));
        engine.tick(clock.instant());

        assertEquals(List.of("g9:alarm_raised"), notifier.sent);
    }

    @Test
    void unacknowledgedAlarmEscalates() {
        engine.onAlarmRaised(json(ALARM));

        advance(Duration.ofSeconds(120));
        engine.tick(clock.instant());

        assertEquals(List.of("g9:alarm_raised", "sup-1:alarm_unacknowledged", "sup-2:alarm_unacknowledged"),
                notifier.sent);
    }

    private void advance(Duration duration) {
        clock.advance(duration);
    }

    private static JsonNode json(String value) {
        try {
            return MAPPER.readTree(value);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static final class RecordingNotifier implements Notifier {
        private final List<String> sent = new ArrayList<>();

        @Override
        public void notify(String userId, String kind, String body, String entity, String entityId) {
            sent.add(userId + ":" + kind);
        }
    }

    private static final class FakeDirectory implements UserDirectory {
        private final Map<String, List<User>> users = new HashMap<>();

        @Override
        public List<User> byRole(String role) {
            return users.getOrDefault(role, List.of());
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
