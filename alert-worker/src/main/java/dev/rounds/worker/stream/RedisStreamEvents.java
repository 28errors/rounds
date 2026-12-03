package dev.rounds.worker.stream;

import io.lettuce.core.Consumer;
import io.lettuce.core.RedisBusyException;
import io.lettuce.core.RedisClient;
import io.lettuce.core.SetArgs;
import io.lettuce.core.StreamMessage;
import io.lettuce.core.XAutoClaimArgs;
import io.lettuce.core.XGroupCreateArgs;
import io.lettuce.core.XReadArgs;
import io.lettuce.core.XReadArgs.StreamOffset;
import io.lettuce.core.api.sync.RedisCommands;
import io.lettuce.core.models.stream.ClaimedMessages;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Lettuce implementation of {@link StreamEvents}: one connection, synchronous commands. */
public final class RedisStreamEvents implements StreamEvents {

    private static final int BATCH = 10;
    private static final int MAX_CLAIM_BATCHES = 100;

    private final RedisCommands<String, String> commands;
    private final String stream;
    private final String group;
    private final long dedupeTtlSeconds;

    public RedisStreamEvents(RedisClient client, String stream, String group, long dedupeTtlSeconds) {
        this.commands = client.connect().sync();
        this.stream = stream;
        this.group = group;
        this.dedupeTtlSeconds = dedupeTtlSeconds;
    }

    public void ensureGroup() {
        try {
            commands.xgroupCreate(StreamOffset.from(stream, "0"), group,
                    XGroupCreateArgs.Builder.mkstream(true));
        } catch (RedisBusyException alreadyExists) {
            // Group is there; nothing to do.
        } catch (io.lettuce.core.RedisCommandExecutionException e) {
            // fakeredis reports BUSYGROUP with an ERR prefix, which keeps Lettuce from
            // mapping it to RedisBusyException, so recognize it by message instead.
            if (!String.valueOf(e.getMessage()).contains("BUSYGROUP")) {
                throw e;
            }
        }
    }

    @Override
    public List<Entry> readNext(String consumerName) {
        List<StreamMessage<String, String>> messages = commands.xreadgroup(
                Consumer.from(group, consumerName),
                XReadArgs.Builder.count(BATCH).block(Duration.ofSeconds(2)),
                StreamOffset.lastConsumed(stream));
        return entries(messages);
    }

    @Override
    public void ack(String id) {
        commands.xack(stream, group, id);
    }

    @Override
    public List<Entry> claimPending(String consumerName) {
        List<Entry> claimed = new ArrayList<>();
        String cursor = "0-0";
        for (int batch = 0; batch < MAX_CLAIM_BATCHES; batch++) {
            ClaimedMessages<String, String> result = commands.xautoclaim(stream,
                    new XAutoClaimArgs<String>()
                            .consumer(Consumer.from(group, consumerName))
                            .minIdleTime(Duration.ZERO)
                            .startId(cursor)
                            .count(BATCH));
            claimed.addAll(entries(result.getMessages()));
            cursor = result.getId();
            if ("0-0".equals(cursor)) {
                return claimed;
            }
        }
        return claimed;
    }

    @Override
    public String addMissedEvent(String payloadJson) {
        Map<String, String> fields = new LinkedHashMap<>();
        fields.put("event", "round.missed");
        fields.put("payload", payloadJson);
        fields.put("at", Instant.now().toString());
        return commands.xadd(stream, fields);
    }

    @Override
    public boolean tryAcquire(String key) {
        return "OK".equals(commands.set(key, "1", SetArgs.Builder.ex(dedupeTtlSeconds).nx()));
    }

    private static List<Entry> entries(List<StreamMessage<String, String>> messages) {
        List<Entry> entries = new ArrayList<>();
        if (messages == null) {
            return entries;
        }
        for (StreamMessage<String, String> message : messages) {
            entries.add(new Entry(message.getId(), message.getBody()));
        }
        return entries;
    }
}
