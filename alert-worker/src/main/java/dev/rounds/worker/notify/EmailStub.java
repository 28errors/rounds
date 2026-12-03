package dev.rounds.worker.notify;

public final class EmailStub {

    public void send(String userId, String subject, String body) {
        System.out.println("EMAIL to " + userId + " | " + subject + " | " + body);
    }
}
