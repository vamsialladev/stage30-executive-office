# The new loyalty service of a fictional company. Synthetic data only.
# Build the jar first (see README.md). The MOCK directory and the MOCK broker are mounted folders.
FROM eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b
RUN useradd --system --uid 10001 --no-create-home loyalty && install -d -o loyalty /data/broker
COPY target/modern.jar /app/modern.jar
USER 10001
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/modern.jar"]
