package dev.rounds.worker.stream;

import java.util.List;
import java.util.Map;

public interface StreamEvents {

    record Entry(String id, Map<String, String> fields) {
    }

    List<Entry> readNext(String consumerName);

    void ack(String id);

    List<Entry> claimPending(String consumerName);

    String addMissedEvent(String payloadJson);

    boolean tryAcquire(String key);
}
