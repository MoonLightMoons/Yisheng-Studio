package com.voicetransl.course.business;

import com.baomidou.mybatisplus.annotation.*;
import com.fasterxml.jackson.annotation.JsonIgnore;
import java.time.LocalDateTime;

@TableName("vt_audio_group")
public class AudioGroup {
    @TableId(type=IdType.INPUT)
    public String id;
    public String projectId;
    public String name;
    public String background;
    public String mode;
    public Integer revision;
    public LocalDateTime createdAt;
    public LocalDateTime updatedAt;
}
