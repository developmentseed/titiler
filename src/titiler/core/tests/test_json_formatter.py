"""Test titiler.core.middleware.JSONFormatter."""

import json
import logging
import pathlib
import sys

import numpy as np

from titiler.core.middleware import JSONFormatter


def test_json_formatter_extra_fields():
    """Extra fields keep their JSON shape, and the standard attributes stay out.

    Guards the debug logs of the TiTiler apps: a text formatter drops the request
    fields that `LoggerMiddleware` passes as `extra`, or flattens them into a
    string a log pipeline cannot query.
    """
    record = logging.makeLogRecord(
        {
            "name": "titiler.requests",
            "levelname": "INFO",
            "msg": "Request received: %s",
            "args": ("/cog/info",),
            "created": 0.0,
            "msecs": 0,
            "titiler.query_params": {"url": "a.tif"},
            "http.referer": None,
            "path": pathlib.PurePosixPath("/a.tif"),
        }
    )

    assert json.loads(JSONFormatter().format(record)) == {
        "asctime": "1970-01-01T00:00:00.000Z",
        "levelname": "INFO",
        "name": "titiler.requests",
        "message": "Request received: /cog/info",
        "titiler.query_params": {"url": "a.tif"},
        "http.referer": None,
        "path": "/a.tif",
    }


def test_json_formatter_exception():
    """A record with a traceback still renders as a single line.

    A traceback written as text spreads one error over many lines, which a log
    pipeline ingests as separate entries.
    """
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.makeLogRecord({"msg": "failed", "exc_info": sys.exc_info()})

    line = JSONFormatter().format(record)

    assert line.splitlines() == [line]
    assert json.loads(line)["exc_text"].endswith("ValueError: boom")


def test_json_formatter_exc_info_false():
    """`exc_info=False` writes the record without a traceback.

    Callers pass a flag such as `exc_info=debug`, and treating `False` as an
    exception loses the record to a logging error.
    """
    record = logging.makeLogRecord({"msg": "failed", "exc_info": False})

    assert "exc_text" not in json.loads(JSONFormatter().format(record))


def test_json_formatter_stack_info():
    """A record with `stack_info` keeps its call stack.

    `logger.info(..., stack_info=True)` asks for the stack, and dropping it loses
    what the caller asked to record.
    """
    stack = 'Stack (most recent call last):\n  File "app.py", line 1, in <module>'
    record = logging.makeLogRecord({"msg": "checkpoint", "stack_info": stack})

    assert json.loads(JSONFormatter().format(record))["stack_info"] == stack


def test_json_formatter_unencodable_extra_field():
    """Only the extra fields JSON cannot encode become strings.

    Without this, NaN writes a line that strict JSON parsers reject, and a dict
    with tuple keys loses the record to a logging error.
    """
    record = logging.makeLogRecord(
        {
            "name": "titiler",
            "levelname": "INFO",
            "msg": "statistics",
            "created": 0.0,
            "msecs": 0,
            "mean": float("nan"),
            "counts": {(1, 2): 3},
        }
    )

    assert json.loads(JSONFormatter().format(record)) == {
        "asctime": "1970-01-01T00:00:00.000Z",
        "levelname": "INFO",
        "name": "titiler",
        "message": "statistics",
        "mean": "nan",
        "counts": "{(1, 2): 3}",
    }


def test_json_formatter_numpy_scalars():
    """numpy bools and numbers keep their types, and times stay readable strings.

    Without this, a count logged as `np.int64` is written as a string, so a
    numeric query on the field fails. A nanosecond datetime or timedelta would be
    written as a bare integer, and a `np.longdouble` would recurse until Python's
    recursion limit and lose the record.
    """
    record = logging.makeLogRecord(
        {
            "name": "titiler",
            "levelname": "INFO",
            "msg": "statistics",
            "created": 0.0,
            "msecs": 0,
            "count": np.int64(4),
            "valid": np.bool_(True),
            "mean": np.float32(0.5),
            "precise": np.longdouble(1.5),
            "time": np.datetime64("2020-01-01T00:00:00.000000000"),
            "step": np.timedelta64(5, "ns"),
        }
    )

    assert json.loads(JSONFormatter().format(record)) == {
        "asctime": "1970-01-01T00:00:00.000Z",
        "levelname": "INFO",
        "name": "titiler",
        "message": "statistics",
        "count": 4,
        "valid": True,
        "mean": 0.5,
        "precise": 1.5,
        "time": "2020-01-01T00:00:00.000000000",
        "step": "5 nanoseconds",
    }
