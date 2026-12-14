package com.voicetransl.course.security;

import com.voicetransl.course.common.ApiException;
import com.voicetransl.course.user.UserEntity;
import com.voicetransl.course.user.UserService;

import io.jsonwebtoken.JwtException;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.dao.DataAccessException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.List;

public class JwtAuthenticationFilter extends OncePerRequestFilter {
    private final JwtService jwt;
    private final UserService users;
    private final SecurityErrors errors;

    public JwtAuthenticationFilter(JwtService jwt, UserService users, SecurityErrors errors) {
        this.jwt = jwt;
        this.users = users;
        this.errors = errors;
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String header = request.getHeader("Authorization");
        if (header != null) {
            try {
                if (!header.regionMatches(true, 0, "Bearer ", 0, 7)
                        || header.length() <= 7
                        || header.length() > 8192) {
                    throw new IllegalArgumentException("Invalid authorization");
                }
                // Resolve account status and role from the database for each authenticated request.
                UserEntity user = users.active(jwt.verify(header.substring(7)));
                var principal = new UserPrincipal(user.getId(), user.getUsername(), user.getRole());
                var auth =
                        new UsernamePasswordAuthenticationToken(
                                principal,
                                null,
                                List.of(new SimpleGrantedAuthority("ROLE_" + user.getRole())));
                SecurityContextHolder.getContext().setAuthentication(auth);
            } catch (JwtException | IllegalArgumentException | ApiException error) {
                SecurityContextHolder.clearContext();
                errors.unauthorized(response);
                return;
            } catch (DataAccessException error) {
                SecurityContextHolder.clearContext();
                errors.unavailable(response);
                return;
            }
        }
        chain.doFilter(request, response);
    }
}
