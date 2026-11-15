package com.voicetransl.course;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.autoconfigure.security.servlet.UserDetailsServiceAutoConfiguration;

@SpringBootApplication(exclude = UserDetailsServiceAutoConfiguration.class)
@MapperScan({"com.voicetransl.course.user", "com.voicetransl.course.business"})
public class JavaWebApplication {
    public static void main(String[] args) {
        if (java.util.Arrays.asList(args).contains("--bootstrap-admin")) {
            com.voicetransl.course.auth.AdminBootstrap.run(args);
            return;
        }
        SpringApplication.run(JavaWebApplication.class, args);
    }
}
