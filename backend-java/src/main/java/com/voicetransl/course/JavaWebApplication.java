package com.voicetransl.course;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.autoconfigure.security.servlet.UserDetailsServiceAutoConfiguration;

@SpringBootApplication(exclude = UserDetailsServiceAutoConfiguration.class)
@MapperScan("com.voicetransl.course.user")
public class JavaWebApplication {
    public static void main(String[] args) {
        SpringApplication.run(JavaWebApplication.class, args);
    }
}
