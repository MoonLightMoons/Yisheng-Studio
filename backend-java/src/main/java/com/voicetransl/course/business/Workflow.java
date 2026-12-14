package com.voicetransl.course.business;

import com.baomidou.mybatisplus.annotation.*;
import com.fasterxml.jackson.annotation.JsonIgnore;

import java.time.LocalDateTime;

@TableName("vt_workflow")
public class Workflow {
    @TableId(type = IdType.INPUT)
    public String id;

    public String name;
    public String description;
    public Integer revision;
    @JsonIgnore public String graphJson;
    public Boolean enabled;
    public Long createdBy;
    public Long updatedBy;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
