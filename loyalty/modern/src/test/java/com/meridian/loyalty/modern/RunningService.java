package com.meridian.loyalty.modern;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;

/** The whole program on a free port, with its own empty database. The tests speak HTTP and SQL. */
final class RunningService implements AutoCloseable {

    record Reply(int status, String body, String contentType) {
    }

    static final Path CONTRACT = Path.of("src/test/resources/contract");
    static final Path DIRECTORY = CONTRACT.resolve("MOCK_member_directory");
    static final String HEADER =
            "txn_id,type,member_id,amount,currency,points,event_time,reverses_txn_id\n";
    static final List<String> FILES = List.of("postings.csv", "rejected.csv", "ignored.csv",
            "balances.csv", "summary.json");

    private final HttpClient http = HttpClient.newHttpClient();
    private ConfigurableApplicationContext context;

    final TestDatabase database;
    final Path broker;
    Path directory = DIRECTORY;

    RunningService(String drill) throws IOException {
        database = TestDatabase.create();
        broker = Files.createTempDirectory("mock-broker");
        start(drill);
    }

    private List<String> arguments(String drill) {
        return List.of("--server.port=0", "--DB_URL=" + database.url(),
                "--DB_USER=" + TestDatabase.USER, "--DB_PASSWORD=" + TestDatabase.PASSWORD,
                "--LOYALTY_DIRECTORY=" + directory, "--LOYALTY_BROKER=" + broker,
                "--LOYALTY_DRILL=" + drill);
    }

    void start(String drill) {
        context = new SpringApplicationBuilder(ModernApplication.class)
                .run(arguments(drill).toArray(String[]::new));
    }

    void stop() {
        context.close();
    }

    /** Runs the program with a crash drill in a second process and gives its exit code. */
    int crash(String drill, String path, String key, String body)
            throws IOException, InterruptedException {
        Path log = Files.createTempFile("crash", ".log");
        List<String> command = new ArrayList<>(List.of(
                Path.of(System.getProperty("java.home"), "bin", "java").toString(), "-cp",
                System.getProperty("java.class.path"), ModernApplication.class.getName()));
        command.addAll(arguments(drill));
        Process process = new ProcessBuilder(command).redirectErrorStream(true)
                .redirectOutput(log.toFile()).start();
        try {
            int port = portIn(log, process);
            HttpRequest request = HttpRequest.newBuilder(
                            URI.create("http://localhost:" + port + path))
                    .header("Idempotency-Key", key).POST(BodyPublishers.ofString(body)).build();
            try {
                http.send(request, BodyHandlers.ofString());
            } catch (IOException connectionLost) {
                // Expected: the process stops before it can answer.
            }
            if (!process.waitFor(30, TimeUnit.SECONDS)) {
                throw new AssertionError("The drill did not stop the program");
            }
            return process.exitValue();
        } finally {
            process.destroyForcibly();
        }
    }

    private static int portIn(Path log, Process process) throws IOException, InterruptedException {
        for (int i = 0; i < 600 && process.isAlive(); i++) {
            for (String line : Files.readAllLines(log)) {
                int at = line.indexOf("Tomcat started on port ");
                if (at >= 0) {
                    return Integer.parseInt(line.substring(at + 23).split(" ")[0]);
                }
            }
            Thread.sleep(100);
        }
        throw new AssertionError("The second process did not start");
    }

    Reply get(String path) {
        return send(HttpRequest.newBuilder(uri(path)).GET());
    }

    Reply post(String path, String key, String body) {
        return post(path, key, body.getBytes(StandardCharsets.UTF_8));
    }

    Reply post(String path, String key, byte[] body) {
        HttpRequest.Builder request = HttpRequest.newBuilder(uri(path))
                .header("Content-Type", "text/csv").POST(BodyPublishers.ofByteArray(body));
        if (key != null) {
            request.header("Idempotency-Key", key);
        }
        return send(request);
    }

    /** A batch file with these records. */
    Reply batch(String key, String... records) {
        return post("/v1/batches", key, HEADER + String.join("\n", records));
    }

    List<String> files(String key) {
        return FILES.stream().map(name -> get("/v1/batches/" + key + "/files/" + name).body())
                .toList();
    }

    private URI uri(String path) {
        int port = ((WebServerApplicationContext) context).getWebServer().getPort();
        return URI.create("http://localhost:" + port + path);
    }

    private Reply send(HttpRequest.Builder request) {
        try {
            HttpResponse<String> response = http.send(request.build(), BodyHandlers.ofString());
            return new Reply(response.statusCode(), response.body(),
                    response.headers().firstValue("Content-Type").orElse(""));
        } catch (IOException | InterruptedException failed) {
            throw new AssertionError(failed);
        }
    }

    @Override
    public void close() {
        stop();
        database.drop();
    }
}
