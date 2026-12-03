package dev.rounds.worker.track;

import com.fasterxml.jackson.databind.JsonNode;

import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * In-memory state per in-flight round: deadline (due_at + grace), expected checkpoints and scans.
 * Time is passed in explicitly so the tests own the clock.
 *
 * <p>This state is per replica. With a shared consumer group, one round's events can be
 * delivered to different replicas, and the replica that sees the completion has no state
 * for that round, so it escalates nothing. A single worker replica avoids this; running
 * more would need this state in Redis or the stream partitioned by round id.
 */
public final class RoundTracker {

    public record MissedResult(String roundId, String guardId, String cause, List<String> missing) {
    }

    private static final class Tracked {
        final String roundId;
        final String guardId;
        final Instant deadline;
        final Set<String> expected = new LinkedHashSet<>();
        final Set<String> scanned = new HashSet<>();
        boolean completed;
        boolean missed;

        Tracked(String roundId, String guardId, Instant deadline) {
            this.roundId = roundId;
            this.guardId = guardId;
            this.deadline = deadline;
        }

        List<String> unscanned() {
            List<String> missing = new ArrayList<>();
            for (String id : expected) {
                if (!scanned.contains(id)) {
                    missing.add(id);
                }
            }
            return missing;
        }
    }

    private final Map<String, Tracked> rounds = new HashMap<>();

    public void onStarted(JsonNode payload) {
        String roundId = payload.path("round_id").asText();
        Instant dueAt = OffsetDateTime.parse(payload.path("due_at").asText()).toInstant();
        Instant deadline = dueAt.plusSeconds(payload.path("grace_minutes").asLong() * 60L);
        Tracked tracked = new Tracked(roundId, payload.path("guard_id").asText(), deadline);
        for (JsonNode checkpoint : payload.path("checkpoints")) {
            tracked.expected.add(checkpoint.path("id").asText());
        }
        rounds.put(roundId, tracked);
    }

    public void onScan(JsonNode payload) {
        Tracked tracked = rounds.get(payload.path("round_id").asText());
        if (tracked != null) {
            tracked.scanned.add(payload.path("checkpoint_id").asText());
        }
    }

    public MissedResult onCompleted(JsonNode payload) {
        Tracked tracked = rounds.remove(payload.path("round_id").asText());
        if (tracked == null || tracked.completed) {
            return null;
        }
        tracked.completed = true;
        if (tracked.missed) {
            return null;
        }
        List<String> missing = tracked.unscanned();
        if (missing.isEmpty()) {
            return null;
        }
        return new MissedResult(tracked.roundId, tracked.guardId, "skipped_checkpoints", missing);
    }

    public List<MissedResult> checkDeadlines(Instant now) {
        List<MissedResult> missed = new ArrayList<>();
        Iterator<Tracked> iterator = rounds.values().iterator();
        while (iterator.hasNext()) {
            Tracked tracked = iterator.next();
            if (tracked.completed || tracked.missed || now.isBefore(tracked.deadline)) {
                continue;
            }
            tracked.missed = true;
            missed.add(new MissedResult(tracked.roundId, tracked.guardId, "overdue", tracked.unscanned()));
            iterator.remove();
        }
        return missed;
    }
}
