FROM eclipse-temurin:21-jre-jammy

# Official tags can lag Ubuntu security fixes - upgrade OS packages at build.
RUN apt-get update \
    && apt-get -y upgrade \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system worker \
    && useradd --system --gid worker --home-dir /app --shell /usr/sbin/nologin worker

WORKDIR /app
COPY target/alert-worker.jar /app/alert-worker.jar

USER worker

CMD ["java", "-jar", "/app/alert-worker.jar"]
