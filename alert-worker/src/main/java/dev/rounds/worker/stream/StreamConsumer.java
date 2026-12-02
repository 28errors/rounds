package dev.rounds.worker.stream;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import dev.rounds.worker.escalate.EscalationEngine;
import dev.rounds.worker.track.RoundTracker;

import java.time.Clock;
import java.util.function.Consumer;

/** Reads entries, dedupes by entry id, dispatches to the tracker or the escalation engine. */
public final class StreamConsumer {

    private final StreamEvents events;
    private final RoundTracker tracker;
    private final EscalationEngine engine;
    private final Consumer<String> missedPublisher;
    private final ObjectMapper mapper;
    private final Clock clock;
    private final String consumerName;

    public StreamConsumer(StreamEvents events, RoundTracker tracker, EscalationEngine engine,
                          Consumer<String> missedPublisher, ObjectMapper mapper, Clock clock,
                          String consumerName) {
        this.events = events;
        this.tracker = tracker;
        this.engine = engine;
        this.missedPublisher = missedPublisher;
        this.mapper = mapper;
        this.clock = clock;
        this.consumerName = consumerName;
    }

    public void pollOnce() {
        for (StreamEvents.Entry entry : events.readNext(consumerName)) {
            handle(entry);
        }
    }

    /** Replays what a previous instance left in the group's pending list. */
    public void recoverPending() {
        for (StreamEvents.Entry entry : events.claimPending(consumerName)) {
            handle(entry);
        }
    }

    public void tick() {
        for (RoundTracker.MissedResult missed : tracker.checkDeadlines(clock.instant())) {
            publishMissed(missed);
        }
    }

    public void handle(StreamEvents.Entry entry) {
        try {
            if (!events.tryAcquire("seen:" + entry.id())) {
                events.ack(entry.id());
                return;
            }
            String name = entry.fields().get("event");
            JsonNode payload = mapper.readTree(entry.fields().getOrDefault("payload", "{}"));
            switch (name == null ? "" : name) {
                case "round.started" -> tracker.onStarted(payload);
                case "checkpoint.scanned" -> tracker.onScan(payload);
                case "round.completed" -> {
                    RoundTracker.MissedResult missed = tracker.onCompleted(payload);
                    if (missed != null) {
                        publishMissed(missed);
                    }
                }
                case "alarm.raised" -> engine.onAlarmRaised(payload);
                case "alarm.acknowledged" -> engine.onAlarmAcked(payload);
                case "round.missed" -> engine.onRoundMissed(payload);
                default -> System.out.println("[worker] ignoring unknown event " + name + " (" + entry.id() + ")");
            }
            events.ack(entry.id());
        } catch (Exception e) {
            // Leave it pending: another claim (this or the other replica) retries it.
            System.err.println("[worker] failed to handle " + entry.id() + ": " + e);
        }
    }

    private void publishMissed(RoundTracker.MissedResult missed) {
        ObjectNode payload = mapper.createObjectNode();
        payload.put("round_id", missed.roundId());
        payload.put("guard_id", missed.guardId());
        payload.put("cause", missed.cause());
        ArrayNode missing = payload.putArray("missing");
        missed.missing().forEach(missing::add);
        payload.put("detected_at", clock.instant().toString());
        missedPublisher.accept(payload.toString());
    }
}
