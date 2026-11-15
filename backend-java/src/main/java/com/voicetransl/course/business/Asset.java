package com.voicetransl.course.business;

import com.baomidou.mybatisplus.annotation.*;
import com.fasterxml.jackson.annotation.JsonIgnore;
import java.time.LocalDateTime;

@TableName("vt_asset")
public class Asset {
    @TableId(type=IdType.INPUT)
    public String id;
    public String projectId;
    public String filename;
    public String sourceLanguage;
    public Long size;
    public String mediaType;
    @JsonIgnore
    public String storageKey;
    @JsonIgnore
    public String sha256;
    public LocalDateTime createdAt;
}
