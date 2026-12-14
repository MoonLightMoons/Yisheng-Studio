package com.voicetransl.course.business;

import com.fasterxml.jackson.databind.JsonNode;
import com.voicetransl.course.common.ApiException;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Path;
import java.time.Duration;

@Component
public class ExecutorClient {
    private final RestClient http;
    private final String token;
    private final URI origin;
    private final HttpClient downloads =
            HttpClient.newBuilder()
                    .followRedirects(HttpClient.Redirect.NEVER)
                    .connectTimeout(Duration.ofSeconds(3))
                    .build();

    public ExecutorClient(
            @Value("${app.executor.url:http://127.0.0.1:8002}") String url,
            @Value("${app.executor.token:}") String token) {
        URI origin = URI.create(url);
        if (!("http".equals(origin.getScheme()) || "https".equals(origin.getScheme()))
                || origin.getHost() == null
                || origin.getUserInfo() != null
                || origin.getQuery() != null
                || origin.getFragment() != null
                || !(origin.getPath().isEmpty() || origin.getPath().equals("/")))
            throw new IllegalStateException("执行服务地址必须为完整HTTP(S)来源");
        this.token = token;
        this.origin = origin;
        var factory =
                new SimpleClientHttpRequestFactory() {
                    @Override
                    protected void prepareConnection(HttpURLConnection connection, String method)
                            throws IOException {
                        super.prepareConnection(connection, method);
                        connection.setInstanceFollowRedirects(false);
                    }
                };
        factory.setConnectTimeout(Duration.ofSeconds(3));
        factory.setReadTimeout(Duration.ofSeconds(60));
        http = RestClient.builder().baseUrl(url).requestFactory(factory).build();
    }

    private void configured() {
        if (!token.matches("[!-~]{32,4096}"))
            throw new ApiException(
                    HttpStatus.SERVICE_UNAVAILABLE, "EXECUTOR_UNCONFIGURED", "执行服务尚未配置");
    }

    public JsonNode json(HttpMethod method, String path, Object body) {
        configured();
        try {
            var request =
                    http.method(method)
                            .uri(path)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token);
            if (body != null) request.contentType(MediaType.APPLICATION_JSON).body(body);
            return request.retrieve()
                    .onStatus(
                            status -> status.is3xxRedirection(),
                            (req, res) -> {
                                throw unavailable();
                            })
                    .body(JsonNode.class);
        } catch (RestClientResponseException e) {
            throw failure(e);
        } catch (RestClientException e) {
            throw unavailable();
        }
    }

    public void asset(String projectId, Asset asset, Path path) {
        configured();
        var body = new LinkedMultiValueMap<String, Object>();
        body.add(
                "file",
                new FileSystemResource(path) {
                    @Override
                    public String getFilename() {
                        return asset.filename;
                    }
                });
        body.add("source_language", asset.sourceLanguage);
        body.add("name", asset.filename);
        body.add("sha256", asset.sha256);
        try {
            http.put()
                    .uri("/internal/v1/projects/" + projectId + "/audios/" + asset.id)
                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                    .contentType(MediaType.MULTIPART_FORM_DATA)
                    .body(body)
                    .retrieve()
                    .onStatus(
                            status -> status.is3xxRedirection(),
                            (req, res) -> {
                                throw unavailable();
                            })
                    .toBodilessEntity();
        } catch (RestClientResponseException e) {
            throw failure(e);
        } catch (RestClientException e) {
            throw unavailable();
        }
    }

    public ResponseEntity<StreamingResponseBody> download(String path) {
        configured();
        try {
            var result =
                    downloads.send(
                            HttpRequest.newBuilder(origin.resolve(path))
                                    .timeout(Duration.ofMinutes(5))
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .GET()
                                    .build(),
                            HttpResponse.BodyHandlers.ofInputStream());
            if (result.statusCode() != 200) {
                result.body().close();
                if (result.statusCode() == 404)
                    throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "产物不存在");
                throw unavailable();
            }
            var headers = new HttpHeaders();
            headers.setContentType(
                    MediaType.parseMediaType(
                            result.headers()
                                    .firstValue("Content-Type")
                                    .orElse("application/octet-stream")));
            String disposition = result.headers().firstValue("Content-Disposition").orElse(null);
            if (disposition != null) headers.set(HttpHeaders.CONTENT_DISPOSITION, disposition);
            result.headers()
                    .firstValueAsLong("Content-Length")
                    .ifPresent(headers::setContentLength);
            headers.setCacheControl("no-store");
            headers.set("X-Content-Type-Options", "nosniff");
            StreamingResponseBody stream =
                    output -> {
                        try (var input = result.body()) {
                            input.transferTo(output);
                        }
                    };
            return new ResponseEntity<>(stream, headers, HttpStatus.OK);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw unavailable();
        } catch (IOException e) {
            throw unavailable();
        }
    }

    private ApiException failure(RestClientResponseException e) {
        int status = e.getStatusCode().value();
        if (status == 409)
            return new ApiException(HttpStatus.CONFLICT, "EXECUTOR_CONFLICT", "执行状态或资源版本冲突");
        if (status == 400 || status == 422) {
            String code = "EXECUTOR_VALIDATION";
            Object details = null;
            try {
                var parsed =
                        new com.fasterxml.jackson.databind.ObjectMapper()
                                .readTree(e.getResponseBodyAsByteArray());
                JsonNode error = parsed.path("detail").path("error");
                if (error.isMissingNode()) error = parsed.path("error");
                String candidate = error.path("code").asText();
                if (candidate.matches("[A-Z][A-Z0-9_]{0,79}")) code = candidate;
                var clean = new java.util.ArrayList<java.util.Map<String, String>>();
                JsonNode issues = error.path("details");
                if (!issues.isArray()) issues = parsed.path("errors");
                if (issues.isArray())
                    for (JsonNode issue : issues) {
                        var item = new java.util.LinkedHashMap<String, String>();
                        for (String key :
                                java.util.List.of("code", "node_id", "edge_id", "field", "port")) {
                            String value = issue.path(key).asText();
                            if (value.matches("[A-Za-z0-9_.-]{1,128}")) item.put(key, value);
                        }
                        if (!item.isEmpty()) clean.add(item);
                    }
                if (!clean.isEmpty()) details = java.util.Map.of("errors", clean);
            } catch (Exception ignored) {
                /* Upstream bodies and secrets are never echoed. */
            }
            return new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, code, "执行配置校验失败", details);
        }
        if (status == 404) return new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "执行资源不存在");
        return unavailable();
    }

    private ApiException unavailable() {
        return new ApiException(
                HttpStatus.BAD_GATEWAY, "EXECUTOR_UNAVAILABLE", "执行服务暂不可用，请使用原请求编号重试");
    }
}
