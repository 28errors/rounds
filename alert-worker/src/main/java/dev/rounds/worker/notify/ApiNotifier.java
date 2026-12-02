package dev.rounds.worker.notify;

import dev.rounds.worker.http.ApiClient;

/** Writes the notification through the API for the in-app feed, then the console email stub. */
public final class ApiNotifier implements Notifier {

    private final ApiClient api;
    private final EmailStub email;

    public ApiNotifier(ApiClient api, EmailStub email) {
        this.api = api;
        this.email = email;
    }

    @Override
    public void notify(String userId, String kind, String body, String entity, String entityId) {
        try {
            api.postNotification(userId, kind, body, entity, entityId);
        } catch (RuntimeException e) {
            System.err.println("[worker] notification to " + userId + " failed: " + e.getMessage());
        }
        email.send(userId, kind, body);
    }
}
