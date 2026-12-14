package com.voicetransl.course.audit;

import com.voicetransl.course.security.UserPrincipal;
import jakarta.servlet.AsyncEvent;
import jakarta.servlet.AsyncListener;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.servlet.AsyncHandlerInterceptor;
import org.springframework.web.servlet.HandlerMapping;

@Component
public class OperationAuditInterceptor implements AsyncHandlerInterceptor {
    private static final Logger LOGGER = LoggerFactory.getLogger(OperationAuditInterceptor.class);
    private static final String STATE = OperationAuditInterceptor.class.getName() + ".state";
    private static final String CONFIRMED_ACTOR = OperationAuditInterceptor.class.getName() + ".actor";
    private final AuditService audit;

    public OperationAuditInterceptor(AuditService audit) {
        this.audit = audit;
    }

    public static void confirmActor(HttpServletRequest request, long userId, String username) {
        request.setAttribute(CONFIRMED_ACTOR, new Actor(userId, username));
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        Object pattern = request.getAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE);
        if (!(handler instanceof HandlerMethod) || !(pattern instanceof String route)
                || !route.startsWith("/api/v1/") || route.length() > 255
                || "OPTIONS".equals(request.getMethod()) || request.getAttribute(STATE) != null) {
            return true;
        }

        var authentication = SecurityContextHolder.getContext().getAuthentication();
        Actor actor = authentication != null && authentication.getPrincipal() instanceof UserPrincipal principal
                ? new Actor(principal.id(), principal.username()) : null;
        String method = request.getMethod().matches("[A-Z]{1,16}") ? request.getMethod() : "OTHER";
        request.setAttribute(STATE, new State(actor, method, route, System.nanoTime(), new AtomicBoolean()));
        return true;
    }

    @Override
    public void afterCompletion(
            HttpServletRequest request, HttpServletResponse response, Object handler, Exception error) {
        complete(request, response, error);
    }

    @Override
    public void afterConcurrentHandlingStarted(
            HttpServletRequest request, HttpServletResponse response, Object handler) {
        if (!(request.getAttribute(STATE) instanceof State)) {
            return;
        }
        // The async thread may have no security context. Reuse the initial request snapshot.
        request.getAsyncContext().addListener(new AsyncListener() {
            @Override
            public void onComplete(AsyncEvent event) {
                complete(request, response, event.getThrowable());
            }

            @Override
            public void onStartAsync(AsyncEvent event) {
                event.getAsyncContext().addListener(this);
            }

            @Override
            public void onError(AsyncEvent event) {
                // Completion sees the final response after error handling.
            }

            @Override
            public void onTimeout(AsyncEvent event) {
                // Completion sees the final response after timeout handling.
            }
        });
    }

    private void complete(HttpServletRequest request, HttpServletResponse response, Throwable error) {
        if (!(request.getAttribute(STATE) instanceof State state) || !state.written().compareAndSet(false, true)) {
            return;
        }
        Actor actor = request.getAttribute(CONFIRMED_ACTOR) instanceof Actor confirmed ? confirmed : state.actor();
        String username = actor != null && actor.username() != null && actor.username().matches("[a-z0-9_]{3,32}")
                ? actor.username() : null;
        int status = error != null && response.getStatus() < 400 ? 500 : response.getStatus();
        try {
            audit.record(actor == null ? null : actor.id(), username, state.method(), state.route(), status,
                    TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - state.started()));
        } catch (DataAccessException ignored) {
            LOGGER.warn("操作审计写入失败");
        }
    }

    private record Actor(long id, String username) {
    }

    private record State(Actor actor, String method, String route, long started, AtomicBoolean written) {
    }
}
