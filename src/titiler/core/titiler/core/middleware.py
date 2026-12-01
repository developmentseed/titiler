"""Titiler middlewares, and the JSON formatter for their log records."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import numpy as np
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from titiler.core import telemetry


@dataclass(frozen=True)
class CacheControlMiddleware:
    """MiddleWare to add CacheControl in response headers.

    Args:
        app (ASGIApp): starlette/FastAPI application.
        cachecontrol (str): Cache-Control string to add to the response.
        exclude_path (set): Set of regex expression to use to filter the path.

    """

    app: ASGIApp
    cachecontrol: str | None = None
    cachecontrol_max_http_code: int = 500
    exclude_path: set[str] = field(default_factory=set)

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        """Handle call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message):
            """Send Message."""
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                if self.cachecontrol and not response_headers.get("Cache-Control"):
                    if (
                        scope["method"] in ["HEAD", "GET"]
                        and message["status"] < self.cachecontrol_max_http_code
                        and not any(
                            re.match(path, scope["path"]) for path in self.exclude_path
                        )
                    ):
                        response_headers["Cache-Control"] = self.cachecontrol

            await send(message)

        await self.app(scope, receive, send_wrapper)


@dataclass(frozen=True)
class TotalTimeMiddleware:
    """MiddleWare to add Total process time in response headers.

    Args:
        app (ASGIApp): starlette/FastAPI application.

    """

    app: ASGIApp

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        """Handle call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_time = time.time()

        async def send_wrapper(message: Message):
            """Send Message."""
            nonlocal start_time

            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                process_time = time.time() - start_time
                app_time = "total;dur={}".format(round(process_time * 1000, 2))

                timings = response_headers.get("Server-Timing")
                response_headers["Server-Timing"] = (
                    f"{timings}, {app_time}" if timings else app_time
                )

            await send(message)

        await self.app(scope, receive, send_wrapper)


@dataclass(frozen=True)
class LoggerMiddleware:
    """MiddleWare to add logging."""

    app: ASGIApp
    logger: logging.Logger = field(
        default_factory=lambda: logging.getLogger("titiler.requests")
    )

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        """Handle call."""
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        request = Request(scope, receive=receive)
        data = {
            "http.method": request.method,
            "http.url": str(request.url),
            "http.scheme": request.url.scheme,
            "http.host": request.headers.get("host", request.url.hostname or "unknown"),
            "http.target": request.scope["path"]
            + (f"?{request.url.query}" if request.url.query else ""),
            "http.user_agent": request.headers.get("user-agent"),
            "http.referer": next(
                (request.headers.get(attr) for attr in ["referer", "referrer"]),
                None,
            ),
            "http.request.header.content-length": request.headers.get("content-length"),
            "http.request.header.accept-encoding": request.headers.get(
                "accept-encoding"
            ),
            "http.request.header.origin": request.headers.get("origin"),
            "net.host.name": request.url.hostname,
            "net.host.port": request.url.port,
            "titiler.query_params": dict(request.query_params),
        }

        telemetry.add_span_attributes(telemetry.flatten_dict(data))

        exception: Exception | None = None
        try:
            await self.app(scope, receive, send)
        except Exception as e:
            exception = e

        if route := scope.get("route"):
            data["http.route"] = route.path

        data["titiler.path_params"] = request.path_params

        self.logger.info(
            f"Request received: {request.scope['path']} {request.method}",
            extra=data,
        )
        if exception:
            raise exception


# Attributes every LogRecord has. Anything else came from `extra=` or from a
# record factory such as OpenTelemetry's LoggingInstrumentor.
_RECORD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "asctime",
    "message",
}


# The Python type for each numpy dtype kind that JSON writes as a bool or a number.
_PY_TYPE_BY_KIND = {"b": bool, "i": int, "u": int, "f": float}


def _json_default(value: object) -> object:
    """Return a numpy bool or number as its Python value, or else its string form."""
    if isinstance(value, np.generic) and value.dtype.kind in _PY_TYPE_BY_KIND:
        return _PY_TYPE_BY_KIND[value.dtype.kind](value)

    return str(value)


# The JSON options every call in JSONFormatter shares. `allow_nan=False` makes NaN
# and infinity raise, instead of writing tokens that are not valid JSON.
_RECORD_ENCODER = json.JSONEncoder(default=_json_default, allow_nan=False)


class JSONFormatter(logging.Formatter):
    """Render a log record and its extra fields as one JSON line."""

    # These override the logging.Formatter defaults that formatTime reads, so that
    # "asctime" is ISO 8601 UTC, e.g., "2026-12-01T16:53:52.584Z". `staticmethod`
    # tells type checkers that `gmtime` takes no `self`.
    converter = staticmethod(time.gmtime)
    default_time_format = "%Y-%m-%dT%H:%M:%S"
    default_msec_format = "%s.%03dZ"

    def format(self, record: logging.LogRecord) -> str:
        """Format the record as JSON."""
        # The formatter's own keys are LogRecord attribute names, which
        # `_RECORD_ATTRS` keeps out of the extra fields, so the two never collide.
        data = {
            "asctime": self.formatTime(record, self.datefmt),
            "levelname": record.levelname,
            "name": record.name,
            "message": record.getMessage(),
            **{k: v for k, v in vars(record).items() if k not in _RECORD_ATTRS},
        }

        if record.exc_info:
            data["exc_text"] = self.formatException(record.exc_info)

        if record.stack_info:
            data["stack_info"] = self.formatStack(record.stack_info)

        try:
            return _RECORD_ENCODER.encode(data)
        except (TypeError, ValueError):
            # Some extra field cannot be encoded as JSON (e.g., NaN or a dict with a
            # non-string key). Write each such field as a string, and keep the rest.
            return _RECORD_ENCODER.encode({k: _json_value(v) for k, v in data.items()})


def _json_value(value: object) -> object:
    """Return the value if JSON can encode it, otherwise its string form."""
    try:
        _RECORD_ENCODER.encode(value)
    except (TypeError, ValueError):
        return str(value)

    return value


@dataclass(frozen=True)
class LowerCaseQueryStringMiddleware:
    """Middleware to make URL parameters case-insensitive.
    taken from: https://github.com/tiangolo/fastapi/issues/826

    """

    app: ASGIApp

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        """Handle call."""
        if scope["type"] == "http":
            request = Request(scope)
            DECODE_FORMAT = "latin-1"
            query_items = [
                (k.lower(), v) for k, v in request.query_params.multi_items()
            ]
            query_string = urlencode(query_items, doseq=True)
            request.scope["query_string"] = query_string.encode(DECODE_FORMAT)

        await self.app(scope, receive, send)
