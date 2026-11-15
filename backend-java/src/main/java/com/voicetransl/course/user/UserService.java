package com.voicetransl.course.user;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.voicetransl.course.common.ApiException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

@Service
public class UserService {
    private final UserMapper users;

    public UserService(UserMapper users) { this.users = users; }

    public UserEntity byUsername(String username) {
        return users.selectOne(Wrappers.<UserEntity>lambdaQuery().eq(UserEntity::getUsername, username));
    }

    public UserEntity active(long id) {
        UserEntity user = users.selectById(id);
        if (user == null || !"ACTIVE".equals(user.getStatus())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "认证无效或已过期");
        }
        return user;
    }
}
