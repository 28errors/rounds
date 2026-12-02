package dev.rounds.worker.stream;

import java.util.List;
import java.util.Map;

/**
 * The only seam to Redis. Tests fake this; production uses {@link RedisStreamEvents}.
 */
public interface StreamEvents {

    record Entry(String id, Map<String, String> fields) {
    }

    /** XREADGROUP on '>' — up to 10 entries, blocking briefly. */
    List<Entry> readNext(String consumerName);

    void ack(String id);

    /** XAUTOCLAIM from the smallest pending id until the cursor wraps: restart recovery. */
    List<Entry> claimPending(String consumerName);

    /** XADD of a round.missed entry; returns the new entry id. */
    String addMissedEvent(String payloadJson);

    /** SET key 1 NX EX ttl — true when this caller won the key. */
    boolean tryAcquire(String key);
}
