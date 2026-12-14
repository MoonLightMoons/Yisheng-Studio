package com.voicetransl.course.business;

import com.baomidou.mybatisplus.annotation.*;
import com.fasterxml.jackson.annotation.JsonIgnore;

import java.time.LocalDateTime;

@TableName("vt_execution")
public class Execution {
    @TableId(type = IdType.INPUT)
    public String id;

    public String projectId;
    public String workflowId;
    public Integer workflowVersion;
    public Long requestedBy;
    @JsonIgnore public String snapshotJson;
    public String status;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
