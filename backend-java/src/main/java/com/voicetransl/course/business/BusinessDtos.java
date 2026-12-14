package com.voicetransl.course.business;

import com.fasterxml.jackson.databind.JsonNode;

import jakarta.validation.constraints.*;

import java.util.List;
import java.util.Map;

public final class BusinessDtos {
    private BusinessDtos() {}

    public record Page<T>(List<T> items, long total, int limit, int offset) {}

    public record ProjectWrite(
            @NotBlank @Size(max = 120) String name,
            @Size(max = 10000) String description,
            @Positive Integer revision) {}

    public record GroupWrite(
            @NotBlank @Size(max = 120) String name,
            @Size(max = 65536) String background,
            @Pattern(regexp = "independent|shared|continuous") @NotNull String mode,
            @NotNull @Size(max = 1000) List<@NotBlank String> assetIds,
            @Positive Integer revision) {}

    public record WorkflowWrite(
            @NotBlank @Size(max = 120) String name,
            @Size(max = 10000) String description,
            @Positive Integer revision) {}

    public record Publish(@Min(1) int revision) {}

    public record Run(
            @NotBlank String workflowId,
            @Min(1) int version,
            @NotNull @Size(max = 100) Map<@NotBlank String, @NotNull JsonNode> bindings,
            String requestId) {}

    public record Version(
            String workflowId, int version, JsonNode graph, JsonNode bindings, Object createdAt) {}

    public record GroupView(
            String id,
            String projectId,
            String name,
            String background,
            String mode,
            int revision,
            List<String> assetIds,
            Object createdAt,
            Object updatedAt) {}
}
