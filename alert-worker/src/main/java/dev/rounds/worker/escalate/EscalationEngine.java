package dev.rounds.worker.escalate;

import com.fasterxml.jackson.databind.JsonNode;
import dev.rounds.worker.UserDirectory;
import dev.rounds.worker.notify.Notifier;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

/**
 * Three levels: guard (immediately), supervisors, admins. Each level is gated through
 * {@link DedupeGate} so a level is notified at most once, even across two replicas or restarts.
 */
public final class EscalationEngine {

    public interface DedupeGate {
        boolean tryAcquire(String key);
    }

    private static final int MAX_LEVEL = 3;

    private final Clock clock;
    private final Notifier notifier;
    private final DedupeGate gate;
    private final UserDirectory directory;
    private final int roundTimeoutSeconds;
    private final int alarmTimeoutSeconds;
    private final Map<UUID, Escalation> open = new LinkedHashMap<>();

    public EscalationEngine(Clock clock, Notifier notifier, DedupeGate gate, UserDirectory directory,
                            int roundTimeoutSeconds, int alarmTimeoutSeconds) {
        this.clock = clock;
        this.notifier = notifier;
        this.gate = gate;
        this.directory = directory;
        this.roundTimeoutSeconds = roundTimeoutSeconds;
        this.alarmTimeoutSeconds = alarmTimeoutSeconds;
    }

    public void onRoundMissed(JsonNode payload) {
        String roundId = payload.path("round_id").asText();
        if (!gate.tryAcquire("escalation:ROUND_MISSED:" + roundId)) {
            return;
        }
        Escalation escalation = new Escalation(
                Escalation.Kind.ROUND_MISSED, payload.path("guard_id").asText(), roundId, null, clock.instant());
        open.put(escalation.id(), escalation);
        notifier.notify(escalation.subjectId(), "round_missed",
                "Round " + roundId + " was missed (" + payload.path("cause").asText("overdue") + ")",
                "round", roundId);
    }

    public void onAlarmRaised(JsonNode payload) {
        String alarmId = payload.path("alarm_id").asText();
        Escalation escalation = new Escalation(
                Escalation.Kind.ALARM, payload.path("raised_by").asText(), null, alarmId, clock.instant());
        open.put(escalation.id(), escalation);
        notifier.notify(escalation.subjectId(), "alarm_raised",
                "Alarm " + alarmId + " raised at site " + payload.path("site_id").asText(),
                "alarm", alarmId);
    }

    public void onAlarmAcked(JsonNode payload) {
        String alarmId = payload.path("alarm_id").asText();
        for (Escalation escalation : open.values()) {
            if (escalation.kind() == Escalation.Kind.ALARM && alarmId.equals(escalation.alarmId())) {
                escalation.complete();
            }
        }
    }

    public void tick(Instant now) {
        Iterator<Escalation> iterator = open.values().iterator();
        while (iterator.hasNext()) {
            Escalation escalation = iterator.next();
            if (escalation.done()) {
                iterator.remove();
                continue;
            }
            int timeout = escalation.kind() == Escalation.Kind.ALARM ? alarmTimeoutSeconds : roundTimeoutSeconds;
            if (Duration.between(escalation.lastLevelAt(), now).getSeconds() < timeout) {
                continue;
            }
            if (escalation.level() >= MAX_LEVEL) {
                escalation.complete();
                iterator.remove();
                continue;
            }
            int next = escalation.level() + 1;
            escalation.advance(next, now);
            if (!gate.tryAcquire("notify:" + escalation.id() + ":" + next)) {
                continue;
            }
            String role = next == 2 ? "supervisor" : "admin";
            for (UserDirectory.User user : directory.byRole(role)) {
                notifier.notify(user.id(), kind(escalation), body(escalation, next),
                        escalation.kind() == Escalation.Kind.ROUND_MISSED ? "round" : "alarm",
                        escalation.kind() == Escalation.Kind.ROUND_MISSED
                                ? escalation.roundId() : escalation.alarmId());
            }
        }
    }

    private static String kind(Escalation escalation) {
        return escalation.kind() == Escalation.Kind.ROUND_MISSED ? "round_missed" : "alarm_unacknowledged";
    }

    private static String body(Escalation escalation, int level) {
        if (escalation.kind() == Escalation.Kind.ROUND_MISSED) {
            return "Round " + escalation.roundId() + " still missed - escalated to level " + level;
        }
        return "Alarm " + escalation.alarmId() + " still unacknowledged - escalated to level " + level;
    }
}
