package dev.rounds.worker.notify;

/** Stand-in for outbound email: writes one line per message to stdout. */
public final class EmailStub {

    public void send(String userId, String subject, String body) {
        System.out.println("EMAIL to " + userId + " | " + subject + " | " + body);
    }
}
