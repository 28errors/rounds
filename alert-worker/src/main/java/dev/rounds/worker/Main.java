package dev.rounds.worker;

import com.fasterxml.jackson.databind.ObjectMapper;
import dev.rounds.worker.escalate.EscalationEngine;
import dev.rounds.worker.http.ApiClient;
import dev.rounds.worker.notify.ApiNotifier;
import dev.rounds.worker.notify.EmailStub;
import dev.rounds.worker.stream.RedisStreamEvents;
import dev.rounds.worker.stream.StreamConsumer;
import dev.rounds.worker.track.RoundTracker;
import io.lettuce.core.RedisClient;

import java.time.Clock;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public final class Main {

    private Main() {
    }

    public static void main(String[] args) {
        Config config;
        try {
            config = Config.fromEnv();
        } catch (IllegalStateException e) {
            System.err.println("[worker] " + e.getMessage());
            System.exit(1);
            return;
        }

        Clock clock = Clock.systemUTC();
        ObjectMapper mapper = new ObjectMapper();
        RedisClient redis = RedisClient.create(config.redisUrl());
        RedisStreamEvents events;
        try {
            events = connect(redis, config);
        } catch (RuntimeException e) {
            System.err.println("[worker] Redis at " + config.redisUrl()
                    + " is unreachable after 3 attempts: " + e.getMessage());
            redis.shutdown();
            System.exit(1);
            return;
        }

        ApiClient api = new ApiClient(config.apiBase(), config.workerToken(), mapper);
        UserDirectory directory = new ApiUserDirectory(api, clock);
        EscalationEngine engine = new EscalationEngine(clock, new ApiNotifier(api, new EmailStub()),
                events::tryAcquire, directory, config.escalationTimeoutSeconds(), config.alarmTimeoutSeconds());
        StreamConsumer consumer = new StreamConsumer(events, new RoundTracker(), engine, events::addMissedEvent,
                mapper, clock, config.consumerName());

        consumer.recoverPending();

        Thread poller = new Thread(() -> poll(consumer), "stream-" + config.consumerName());
        poller.setDaemon(true);
        poller.start();

        ScheduledExecutorService ticker = Executors.newSingleThreadScheduledExecutor();
        ticker.scheduleAtFixedRate(() -> {
            try {
                consumer.tick();
                engine.tick(clock.instant());
            } catch (RuntimeException e) {
                System.err.println("[worker] tick failed: " + e.getMessage());
            }
        }, 1, 1, TimeUnit.SECONDS);

        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            ticker.shutdownNow();
            poller.interrupt();
            redis.shutdown();
            System.out.println("[worker] stopped");
        }));

        System.out.println("[worker] " + config.consumerName() + " consuming " + config.stream()
                + " in group " + config.consumerGroup());
        try {
            poller.join();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static void poll(StreamConsumer consumer) {
        while (!Thread.currentThread().isInterrupted()) {
            try {
                consumer.pollOnce();
            } catch (RuntimeException e) {
                System.err.println("[worker] read failed: " + e.getMessage());
                sleep();
            }
        }
    }

    private static RedisStreamEvents connect(RedisClient redis, Config config) {
        RuntimeException last = null;
        for (int attempt = 1; attempt <= 3; attempt++) {
            try {
                RedisStreamEvents events = new RedisStreamEvents(
                        redis, config.stream(), config.consumerGroup(), config.dedupeTtlSeconds());
                events.ensureGroup();
                return events;
            } catch (RuntimeException e) {
                last = e;
                System.err.println("[worker] Redis attempt " + attempt + " failed: " + e.getMessage());
                sleep();
            }
        }
        throw last;
    }

    private static void sleep() {
        try {
            Thread.sleep(1000);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
    }
}
