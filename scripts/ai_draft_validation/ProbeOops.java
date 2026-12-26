import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.time.Duration;
import java.io.IOException;

// Tomcat 和请求端运行在同一个 --network none 容器，只使用回环地址。
public class ProbeOops {
    private static final HttpClient CLIENT = HttpClient.newHttpClient();
    private static final URI ENDPOINT = URI.create("http://127.0.0.1:8080/rest");

    private static String post(String name, String body, String accept) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(ENDPOINT)
            .timeout(Duration.ofSeconds(45))
            .header("Content-Type", "application/xml;charset=UTF-8")
            .header("Accept", accept)
            .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        HttpResponse<String> response = null;
        for (int i = 0; i < 45; i++) {
            try {
                response = CLIENT.send(request, HttpResponse.BodyHandlers.ofString());
                if (response.statusCode() != 404) break;
            } catch (java.net.ConnectException e) {
                if (i == 44) throw e;
            }
            Thread.sleep(1000);
        }
        if (response == null || response.statusCode() != 200)
            throw new IOException(name + " HTTP " + response);
        String result = response.body();
        Files.writeString(Path.of("/out", name + ".txt"), result);
        System.out.println(name + " " + response.statusCode() + " " +
            response.headers().firstValue("Content-Type") + " " +
            result.substring(0, Math.min(125, result.length())));
        return result;
    }

    public static void main(String[] args) throws Exception {
        String clean = Files.readString(Path.of("/cases/clean.xml"));
        String missing = Files.readString(Path.of("/cases/missing.xml"));
        post("clean", clean, "application/json");
        post("missing", missing, "application/json");
        if (args.length == 0) return;
        post("full", clean.replace("P11", ""), "application/json");
        post("legacy", clean.replace("OntologyUrl", "OntologyURI").replace("P11", ""), "*/*");
    }
}

