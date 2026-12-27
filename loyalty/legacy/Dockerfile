# The old loyalty service of a fictional company. Synthetic data only.
# Build the jar first (see README.md). This image only adds it to a Java 8 runtime.
FROM eclipse-temurin:8-jre@sha256:cba57bb506447fab0e462a01b9ef71b511a0c5cd182c5b05834702daa23cebff
COPY target/legacy.jar /app/legacy.jar
USER 10001:10001
WORKDIR /work
ENTRYPOINT ["java", "-jar", "/app/legacy.jar"]
