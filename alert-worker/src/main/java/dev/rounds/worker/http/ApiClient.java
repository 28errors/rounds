package dev.rounds.worker.http;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

public final class ApiClient {

    public static final class ApiException extends RuntimeException {
        public ApiException(String message) {
            super(message);
        }

        public ApiException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    private static final Duration TIMEOUT = Duration.ofSeconds(5);

    private final HttpClient http;
    private final ObjectMapper mapper;
    private final String baseUrl;
    private final String token;

    public ApiClient(String baseUrl, String token, ObjectMapper mapper) {
        // http/2 tries an h2c upgrade that uvicorn rejects with 400
        this.http = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(TIMEOUT)
                .build();
        this.mapper = mapper;
        this.baseUrl = baseUrl.endsWith("/") ? baseUrl.substring(0, baseUrl.length() - 1) : baseUrl;
        this.token = token;
    }

    public JsonNode get(String path) {
        HttpResponse<String> response = send(request(path).GET().build());
        return read(response);
    }

    public void postNotification(String userId, String kind, String body, String entity, String entityId) {
        ObjectNode payload = mapper.createObjectNode();
        payload.put("user_id", userId);
        payload.put("kind", kind);
        payload.put("body", body);
        payload.put("entity", entity);
        if (entityId == null) {
            payload.putNull("entity_id");
        } else {
            payload.put("entity_id", entityId);
        }
        send(request("/internal/notifications")
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(payload.toString()))
                .build());
    }

    private HttpRequest.Builder request(String path) {
        return HttpRequest.newBuilder(URI.create(baseUrl + path))
                .timeout(TIMEOUT)
                .header("X-Internal-Token", token);
    }

    private HttpResponse<String> send(HttpRequest request) {
        try {
            HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() / 100 != 2) {
                throw new ApiException(request.method() + " " + request.uri().getPath()
                        + " -> " + response.statusCode() + " " + response.body());
            }
            return response;
        } catch (IOException e) {
            throw new ApiException("request to " + request.uri() + " failed: " + e.getMessage(), e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new ApiException("request interrupted", e);
        }
    }

    private JsonNode read(HttpResponse<String> response) {
        try {
            return mapper.readTree(response.body());
        } catch (IOException e) {
            throw new ApiException("unreadable response from " + response.uri().getPath(), e);
        }
    }
}
