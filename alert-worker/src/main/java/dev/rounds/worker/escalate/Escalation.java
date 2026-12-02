package dev.rounds.worker.escalate;

import java.time.Instant;
import java.util.UUID;

/** One open escalation, advanced by {@link EscalationEngine#tick(Instant)}. */
public final class Escalation {

    public enum Kind {
        ROUND_MISSED,
        ALARM
    }

    private final UUID id = UUID.randomUUID();
    private final Kind kind;
    private final String subjectId;
    private final String roundId;
    private final String alarmId;
    private final Instant startedAt;
    private int level = 1;
    private Instant lastLevelAt;
    private boolean done;

    public Escalation(Kind kind, String subjectId, String roundId, String alarmId, Instant startedAt) {
        this.kind = kind;
        this.subjectId = subjectId;
        this.roundId = roundId;
        this.alarmId = alarmId;
        this.startedAt = startedAt;
        this.lastLevelAt = startedAt;
    }

    public UUID id() {
        return id;
    }

    public Kind kind() {
        return kind;
    }

    public String subjectId() {
        return subjectId;
    }

    public String roundId() {
        return roundId;
    }

    public String alarmId() {
        return alarmId;
    }

    public Instant startedAt() {
        return startedAt;
    }

    public int level() {
        return level;
    }

    public Instant lastLevelAt() {
        return lastLevelAt;
    }

    public boolean done() {
        return done;
    }

    public void advance(int nextLevel, Instant at) {
        this.level = nextLevel;
        this.lastLevelAt = at;
    }

    public void complete() {
        this.done = true;
    }
}
