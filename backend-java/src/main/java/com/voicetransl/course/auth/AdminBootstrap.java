package com.voicetransl.course.auth;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

/** Explicit local-only command. Never starts HTTP and never elevates an existing account. */
public final class AdminBootstrap {
    private AdminBootstrap() {}
    public static void run(String[] arguments) {
        try {
            Map<String,String> options=new HashMap<>();
            for(String argument:arguments) {
                int equals=argument.indexOf('=');
                if(equals>0)options.put(argument.substring(0,equals),argument.substring(equals+1));
            }
            String username=options.get("--username");String config=options.get("--config");
            String password=System.getenv("VOICETRANSL_BOOTSTRAP_PASSWORD");
            if(username==null||!username.matches("[a-z0-9_]{3,32}")||config==null||
                    !new PasswordValidator().isValid(password,null))throw new IllegalArgumentException();
            Properties properties=new Properties();
            try(Reader input=Files.newBufferedReader(Path.of(config),StandardCharsets.UTF_8)){properties.load(input);}
            String url=properties.getProperty("spring.datasource.url");
            if(url==null||!url.startsWith("jdbc:mysql:"))throw new IllegalArgumentException();
            try(Connection db=DriverManager.getConnection(url,properties.getProperty("spring.datasource.username"),properties.getProperty("spring.datasource.password"))) {
                try(PreparedStatement check=db.prepareStatement("SELECT COUNT(*) FROM vt_user WHERE username=?")) {
                    check.setString(1,username);try(ResultSet rows=check.executeQuery()) {
                        rows.next();if(rows.getInt(1)>0)throw new IllegalArgumentException();
                    }
                }
                String hash=new BCryptPasswordEncoder(12).encode(password);
                try(PreparedStatement insert=db.prepareStatement("INSERT INTO vt_user(username,display_name,password_hash,role,status) VALUES(?,?,?,'ADMIN','ACTIVE')")) {
                    insert.setString(1,username);insert.setString(2,username);insert.setString(3,hash);insert.executeUpdate();
                }
            }
            System.out.println("管理员已创建；未启动HTTP服务。");
        }catch(Exception error) {
            // No raw SQL errors, connection strings, usernames or passwords in output.
            System.err.println("管理员创建失败：检查配置、用户名与密码；已有账户不会被修改或提升权限。");
            System.exit(1);
        }
    }
}
