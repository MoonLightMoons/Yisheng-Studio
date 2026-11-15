package com.voicetransl.course;

import static org.assertj.core.api.Assertions.*;
import com.sun.net.httpserver.HttpServer;
import com.voicetransl.course.business.*;
import com.voicetransl.course.common.ApiException;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.HttpMethod;

class ExecutorClientTest {
    private static final String TOKEN="synthetic-service-token-for-http-test-only";
    HttpServer origin,destination;ExecutorClient client;
    @TempDir Path temporary;
    @BeforeEach void start()throws Exception {
        origin=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);origin.start();
        destination=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);destination.start();
        client=new ExecutorClient("http://127.0.0.1:"+origin.getAddress().getPort(),TOKEN);
    }
    @AfterEach void stop(){origin.stop(0);destination.stop(0);}
    @Test void redirectsCannotForwardServiceTokenForJsonOrDownloads() {
        AtomicInteger received=new AtomicInteger();
        destination.createContext("/stolen",exchange->{received.incrementAndGet();exchange.sendResponseHeaders(200,-1);exchange.close();});
        origin.createContext("/redirect",exchange->{
            exchange.getResponseHeaders().add("Location","http://127.0.0.1:"+destination.getAddress().getPort()+"/stolen");
            exchange.sendResponseHeaders(302,-1);exchange.close();
        });
        assertThatThrownBy(()->client.json(HttpMethod.GET,"/redirect",null)).isInstanceOf(ApiException.class);
        assertThatThrownBy(()->client.download("/redirect")).isInstanceOf(ApiException.class);
        assertThat(received.get()).isZero();
    }
    @Test void multipartUsesOriginalFilenameAndContentHash()throws Exception {
        AtomicReference<String> captured=new AtomicReference<>(),authorization=new AtomicReference<>();
        origin.createContext("/internal/v1/projects/project/audios/audio",exchange->{
            captured.set(new String(exchange.getRequestBody().readAllBytes(),StandardCharsets.UTF_8));
            authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            exchange.sendResponseHeaders(204,-1);exchange.close();
        });
        Asset asset=new Asset();asset.id="audio";asset.filename="original.wav";asset.sourceLanguage="auto";asset.sha256="a".repeat(64);
        Path opaque=temporary.resolve("opaque-storage-key");Files.write(opaque,new byte[]{1,2,3});
        client.asset("project",asset,opaque);
        assertThat(authorization.get()).isEqualTo("Bearer "+TOKEN);
        assertThat(captured.get()).contains("filename=\"original.wav\"","name=\"sha256\"","a".repeat(64)).doesNotContain("filename=\"opaque-storage-key\"");
    }
    @Test void downloadsStreamAndPreserveOnlyDownloadHeaders()throws Exception {
        byte[] bytes=new byte[1024*1024];java.util.Arrays.fill(bytes,(byte)42);
        origin.createContext("/download",exchange->{
            exchange.getResponseHeaders().add("Content-Type","application/zip");
            exchange.getResponseHeaders().add("Content-Disposition","attachment; filename=synthetic.zip");
            exchange.getResponseHeaders().add("Set-Cookie","do-not-forward=true");
            exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();
        });
        var result=client.download("/download");ByteArrayOutputStream output=new ByteArrayOutputStream();
        assertThat(result.getBody()).isNotNull();result.getBody().writeTo(output);
        assertThat(output.toByteArray()).isEqualTo(bytes);
        assertThat(result.getHeaders().getContentLength()).isEqualTo(bytes.length);
        assertThat(result.getHeaders().getFirst("Set-Cookie")).isNull();
    }
    @Test void malformedOrMissingTokensFailBeforeNetworkAndUpstreamSecretsAreNotEchoed() {
        ExecutorClient unconfigured=new ExecutorClient("https://executor.example.org","");
        assertThatThrownBy(()->unconfigured.json(HttpMethod.GET,"/health",null)).isInstanceOfSatisfying(ApiException.class,error->assertThat(error.status().value()).isEqualTo(503));
        origin.createContext("/invalid",exchange->{
            byte[] body="{\"error\":{\"code\":\"INVALID_WORKFLOW\",\"message\":\"secret-do-not-echo\",\"details\":[{\"node_id\":\"input\",\"code\":\"PORT_MISSING\",\"credential\":\"secret-do-not-echo\"}]}}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type","application/json");exchange.sendResponseHeaders(422,body.length);exchange.getResponseBody().write(body);exchange.close();
        });
        assertThatThrownBy(()->client.json(HttpMethod.POST,"/invalid",java.util.Map.of())).isInstanceOfSatisfying(ApiException.class,error->{
            assertThat(error.code()).isEqualTo("INVALID_WORKFLOW");assertThat(error.getMessage()).doesNotContain("secret-do-not-echo");
            assertThat(error.details().toString()).contains("input","PORT_MISSING").doesNotContain("secret-do-not-echo");
        });
    }
}
