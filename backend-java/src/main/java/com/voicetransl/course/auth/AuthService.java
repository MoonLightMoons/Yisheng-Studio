package com.voicetransl.course.auth;

import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.JwtService;
import com.voicetransl.course.user.UserEntity;
import com.voicetransl.course.user.UserMapper;
import com.voicetransl.course.user.UserResponse;
import com.voicetransl.course.user.UserService;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.Locale;

@Service
public class AuthService {
    private final UserMapper mapper;
    private final UserService users;
    private final PasswordEncoder passwords;
    private final JwtService jwt;
    private final String dummyHash;

    public AuthService(
            UserMapper mapper, UserService users, PasswordEncoder passwords, JwtService jwt) {
        this.mapper = mapper;
        this.users = users;
        this.passwords = passwords;
        this.jwt = jwt;
        dummyHash = passwords.encode("not-a-real-user-password");
    }

    @Transactional
    public UserResponse register(RegisterRequest request) {
        String username = request.username().toLowerCase(Locale.ROOT);
        UserEntity user = new UserEntity();
        user.setUsername(username);
        user.setDisplayName(
                request.displayName() == null || request.displayName().isBlank()
                        ? username
                        : request.displayName());
        user.setPasswordHash(passwords.encode(request.password()));
        // Public registration assigns the ordinary user role on the server.
        user.setRole("USER");
        user.setStatus("ACTIVE");
        try {
            mapper.insert(user);
        } catch (DuplicateKeyException error) {
            throw new ApiException(HttpStatus.CONFLICT, "USERNAME_TAKEN", "用户名已存在");
        }
        return UserResponse.from(mapper.selectById(user.getId()));
    }

    public LoginResponse login(LoginRequest request) {
        UserEntity user = users.byUsername(request.username().toLowerCase(Locale.ROOT));
        // Verify a dummy hash for unknown usernames to keep password verification work comparable.
        boolean valid =
                passwords.matches(
                        request.password(), user == null ? dummyHash : user.getPasswordHash());
        if (!valid || user == null || !"ACTIVE".equals(user.getStatus())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "INVALID_CREDENTIALS", "用户名或密码错误");
        }
        return new LoginResponse(
                jwt.issue(user.getId()), "Bearer", jwt.expiresIn(), UserResponse.from(user));
    }
}
