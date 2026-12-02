package dev.rounds.worker;

import com.fasterxml.jackson.databind.JsonNode;
import dev.rounds.worker.http.ApiClient;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Recipients for escalation levels, resolved by role. */
public interface UserDirectory {

    record User(String id, String name, String role) {
    }

    List<User> byRole(String role);
}

/** Reads /internal/users with a 60s per-role cache; a failed lookup degrades to no recipients. */
final class ApiUserDirectory implements UserDirectory {

    private static final Duration TTL = Duration.ofSeconds(60);

    private record Cached(List<User> users, Instant at) {
    }

    private final ApiClient api;
    private final Clock clock;
    private final Map<String, Cached> cache = new HashMap<>();

    ApiUserDirectory(ApiClient api, Clock clock) {
        this.api = api;
        this.clock = clock;
    }

    @Override
    public List<User> byRole(String role) {
        Instant now = clock.instant();
        Cached cached = cache.get(role);
        if (cached != null && Duration.between(cached.at(), now).compareTo(TTL) < 0) {
            return cached.users();
        }
        try {
            List<User> users = parse(api.get("/internal/users?role=" + role));
            cache.put(role, new Cached(users, now));
            return users;
        } catch (RuntimeException e) {
            System.err.println("[worker] user lookup failed for role " + role + ": " + e.getMessage());
            return List.of();
        }
    }

    private static List<User> parse(JsonNode body) {
        List<User> users = new ArrayList<>();
        for (JsonNode node : body) {
            users.add(new User(node.path("id").asText(), node.path("name").asText(), node.path("role").asText()));
        }
        return users;
    }
}
