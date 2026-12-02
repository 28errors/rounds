package dev.rounds.worker.notify;

public interface Notifier {

    void notify(String userId, String kind, String body, String entity, String entityId);
}
