package com.voicetransl.course.admin;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.security.UserPrincipal;
import com.voicetransl.course.user.UserEntity;
import com.voicetransl.course.user.UserMapper;
import com.voicetransl.course.user.UserResponse;
import java.util.Locale;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AdminUserService {
    private final UserMapper users;

    public AdminUserService(UserMapper users) {
        this.users = users;
    }

    @Transactional(readOnly = true)
    public AdminPage<UserResponse> search(
            UserPrincipal actor, String username, String role, String status, int limit, int offset) {
        AdminAccess.require(actor);
        AdminPage.validate(limit, offset);
        if ((username != null && !username.matches("[A-Za-z0-9_]{0,32}"))
                || (role != null && !role.matches("USER|ADMIN"))
                || (status != null && !status.matches("ACTIVE|DISABLED"))) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "用户筛选参数无效");
        }

        var filter = Wrappers.<UserEntity>lambdaQuery()
                .eq(role != null, UserEntity::getRole, role)
                .eq(status != null, UserEntity::getStatus, status);
        if (username != null && !username.isEmpty()) {
            filter.apply("LOCATE({0}, username) > 0", username.toLowerCase(Locale.ROOT));
        }
        long total = users.selectCount(filter);
        var rows = users.selectList(filter.select(UserEntity::getId, UserEntity::getUsername,
                        UserEntity::getDisplayName, UserEntity::getRole, UserEntity::getStatus, UserEntity::getCreatedAt)
                .orderByDesc(UserEntity::getId).last("LIMIT " + limit + " OFFSET " + offset));
        return new AdminPage<>(rows.stream().map(UserResponse::from).toList(), total, limit, offset);
    }

    @Transactional
    public UserResponse setStatus(UserPrincipal actor, long id, String status) {
        AdminAccess.require(actor);
        if (status == null || !status.matches("ACTIVE|DISABLED")) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "用户状态无效");
        }
        // Hold the target row until the role check and update both complete.
        UserEntity target = users.selectOne(Wrappers.<UserEntity>lambdaQuery()
                .eq(UserEntity::getId, id).last("FOR UPDATE"));
        if (target == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "NOT_FOUND", "用户不存在");
        }
        if (actor.id() == id || !"USER".equals(target.getRole())) {
            throw new ApiException(HttpStatus.FORBIDDEN, "FORBIDDEN", "不能修改自己的账号或管理员账号");
        }
        if (!status.equals(target.getStatus())) {
            users.update(Wrappers.<UserEntity>lambdaUpdate()
                    .eq(UserEntity::getId, id).set(UserEntity::getStatus, status));
            target.setStatus(status);
        }
        return UserResponse.from(target);
    }
}
