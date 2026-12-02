package dev.rounds.worker;

import java.util.UUID;

public record Config(
        String redisUrl,
        String apiBase,
        String workerToken,
        String stream,
        String consumerGroup,
        String consumerName,
        int escalationTimeoutSeconds,
        int alarmTimeoutSeconds,
        long dedupeTtlSeconds) {

    public static Config fromEnv() {
        String token = env("WORKER_TOKEN", "");
        if (token.isBlank()) {
            throw new IllegalStateException(
                    "WORKER_TOKEN is required (must equal the API's WORKER_TOKEN); set it in the environment");
        }
        return new Config(
                env("REDIS_URL", "redis://localhost:6379/0"),
                env("API_BASE", "http://localhost:8000"),
                token,
                env("STREAM", "rounds:events"),
                env("CONSUMER_GROUP", "rounds-worker"),
                env("CONSUMER_NAME", "worker-" + UUID.randomUUID().toString().substring(0, 8)),
                intEnv("ESCALATION_TIMEOUT_SECONDS", 60),
                intEnv("ALARM_TIMEOUT_SECONDS", 120),
                longEnv("DEDUPE_TTL_SECONDS", 86400));
    }

    private static String env(String key, String fallback) {
        String value = System.getenv(key);
        return value == null || value.isBlank() ? fallback : value;
    }

    private static int intEnv(String key, int fallback) {
        String value = System.getenv(key);
        return value == null || value.isBlank() ? fallback : Integer.parseInt(value.trim());
    }

    private static long longEnv(String key, long fallback) {
        String value = System.getenv(key);
        return value == null || value.isBlank() ? fallback : Long.parseLong(value.trim());
    }
}
