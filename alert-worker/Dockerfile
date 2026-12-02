FROM eclipse-temurin:21-jre-jammy

RUN groupadd --system worker \
    && useradd --system --gid worker --home-dir /app --shell /usr/sbin/nologin worker

WORKDIR /app
COPY target/alert-worker.jar /app/alert-worker.jar

USER worker

CMD ["java", "-jar", "/app/alert-worker.jar"]
