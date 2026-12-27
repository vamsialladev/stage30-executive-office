package com.meridian.loyalty.modern.web;

import java.io.IOException;
import java.io.Writer;
import java.nio.charset.StandardCharsets;

import org.apache.catalina.connector.Request;
import org.apache.catalina.connector.Response;
import org.apache.catalina.core.StandardHost;
import org.apache.catalina.valves.ErrorReportValve;
import org.springframework.boot.tomcat.ConfigurableTomcatWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;

/**
 * Tomcat refuses some requests before this program sees them, for example a path with %zz. It
 * would answer in HTML. This gives those answers the same JSON form.
 */
@Component
class UnreadableRequests implements WebServerFactoryCustomizer<ConfigurableTomcatWebServerFactory> {

    @Override
    public void customize(ConfigurableTomcatWebServerFactory factory) {
        factory.addContextCustomizers(context -> ((StandardHost) context.getParent())
                .setErrorReportValveClass(JsonReport.class.getName()));
    }

    /** Tomcat makes this object by its class name. */
    public static final class JsonReport extends ErrorReportValve {

        @Override
        protected void report(Request request, Response response, Throwable failure) {
            if (response.getStatus() < 400 || response.getContentWritten() > 0
                    || !response.setErrorReported()) {
                return;
            }
            byte[] body = Errors.ofStatus(HttpStatusCode.valueOf(response.getStatus())).getBody();
            try {
                response.setContentType(MediaType.APPLICATION_JSON_VALUE);
                Writer writer = response.getReporter();
                if (writer != null) {
                    writer.write(new String(body, StandardCharsets.UTF_8));
                    response.finishResponse();
                }
            } catch (IOException | IllegalStateException clientIsGone) {
                // Nobody is left to read the answer.
            }
        }
    }
}
