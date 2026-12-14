package com.voicetransl.course.audit;

import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;

import com.voicetransl.course.security.UserPrincipal;
import jakarta.servlet.AsyncEvent;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.servlet.HandlerMapping;

class OperationAuditInterceptorTest {
    @Test
    void asyncCompletionRecordsOriginalActorAndRouteOnce() throws Exception {
        var audit = mock(AuditService.class);
        var interceptor = new OperationAuditInterceptor(audit);
        var request = new MockHttpServletRequest("GET", "/api/v1/projects/sensitive/download");
        request.setAttribute(HandlerMapping.BEST_MATCHING_PATTERN_ATTRIBUTE, "/api/v1/projects/{id}/download");
        request.setAsyncSupported(true);
        var response = new MockHttpServletResponse();
        var handler = new HandlerMethod(this, getClass().getDeclaredMethod(
                "asyncCompletionRecordsOriginalActorAndRouteOnce"));

        try {
            SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
                    new UserPrincipal(42, "test_user", "USER"), null, List.of()));
            interceptor.preHandle(request, response, handler);
            request.startAsync(request, response);
            interceptor.afterConcurrentHandlingStarted(request, response, handler);
        } finally {
            SecurityContextHolder.clearContext();
        }

        verifyNoInteractions(audit);
        var async = (org.springframework.mock.web.MockAsyncContext) request.getAsyncContext();
        interceptor.preHandle(request, response, handler);
        response.setStatus(206);
        interceptor.afterCompletion(request, response, handler, null);
        for (var listener : async.getListeners()) {
            listener.onComplete(new AsyncEvent(async));
        }

        verify(audit).record(eq(42L), eq("test_user"), eq("GET"),
                eq("/api/v1/projects/{id}/download"), eq(206), anyLong());
    }
}
