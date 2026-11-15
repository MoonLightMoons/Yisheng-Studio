package com.voicetransl.course.business;

import com.baomidou.mybatisplus.annotation.*;
import com.fasterxml.jackson.annotation.JsonIgnore;
import java.time.LocalDateTime;

@TableName("vt_project")
public class Project {
    @TableId(type=IdType.INPUT)
    public String id;
    public Long ownerUserId;
    public String name;
    public String description;
    public Integer revision;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
