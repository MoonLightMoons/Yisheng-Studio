"""Optional course gateway authentication, including non-HTTP bypass protection."""

import hmac

from starlette.responses import JSONResponse


class CourseAuthMiddleware:
    def __init__(self, app, token=None):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        path = scope.get("path", "")
        internal = path == "/internal" or path.startswith("/internal/")
        protected = internal or path == "/api" or path.startswith("/api/")
        if kind not in {"http", "websocket"} or not protected:
            return await self.app(scope, receive, send)
        if internal and not self.token:
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse(
                {"error": {"code": "NOT_FOUND", "message": "接口不存在", "details": None}},
                status_code=404,
            )(scope, receive, send)
        if self.token:
            # The Java bridge uses REST polling; accepting WS auth would create
            # another unneeded browser-facing transport and credential channel.
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            values = [v for k, v in scope.get("headers", []) if k.lower() == b"authorization"]
            expected = f"Bearer {self.token}".encode("ascii")
            if len(values) != 1 or not hmac.compare_digest(values[0], expected):
                return await JSONResponse(
                    {
                        "error": {
                            "code": "INTERNAL_UNAUTHORIZED",
                            "message": "内部服务认证失败",
                            "details": None,
                        }
                    },
                    status_code=401,
                )(scope, receive, send)
        return await self.app(scope, receive, send)
