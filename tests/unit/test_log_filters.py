"""Logging filters: redaction of sensitive values and the request ID on every line."""

import io
import logging
import sys

import pytest

from apps.common.log import RedactingFilter, RequestIdFilter, current_request_id, redact


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("password=hunter2 next=/cart/", "password=[redacted] next=/cart/"),
        ("{'password1': 'two words', 'email': 'x'}", "{'password1': '[redacted]', 'email': 'x'}"),
        ('{"phone": "+380501234567"}', '{"phone": "[redacted]"}'),
        ("<QueryDict: {'line1': ['Main St 1']}>", "<QueryDict: {'line1': [redacted]}>"),
        ("Authorization: Bearer abc.def", "Authorization: [redacted]"),
        (
            "csrfmiddlewaretoken=Zx9 sessionid=k3y",
            "csrfmiddlewaretoken=[redacted] sessionid=[redacted]",
        ),
        ("refresh_token=abc", "refresh_token=[redacted]"),
        ("SECRET_KEY = 'abc'", "SECRET_KEY = '[redacted]'"),
    ],
)
def test_sensitive_values_are_masked(text, expected):
    assert redact(text) == expected


def test_emails_keep_only_the_first_letter_and_the_domain():
    detail = "Key (lower(email))=(jane.doe+shop@example.com.ua) already exists."

    assert redact(detail) == "Key (lower(email))=(j***@example.com.ua) already exists."


@pytest.mark.parametrize(
    "text",
    [
        "Order placed: number=SB-7K3M-9Q2X user id=7",
        "Reservation committed: token=3f2b8c1e-0000-4000-8000-000000000000",
        "Payment succeeded: id=4 order id=9 gateway=test_card",
    ],
)
def test_ordinary_log_lines_are_left_alone(text):
    assert redact(text) == text


def record(msg, *args, exc_info=None):
    return logging.LogRecord("test", logging.ERROR, __file__, 1, msg, args, exc_info)


def test_message_args_are_merged_before_redaction():
    entry = record("Login failed: %s", {"email": "jane@example.com", "password": "pw"})

    RedactingFilter().filter(entry)

    assert (
        entry.getMessage()
        == "Login failed: {'email': 'j***@example.com', 'password': '[redacted]'}"
    )


def test_exception_text_is_redacted():
    try:
        raise ValueError("duplicate key: email=jane@example.com")
    except ValueError:
        entry = record("Sign-up failed", exc_info=sys.exc_info())

    RedactingFilter().filter(entry)

    assert "j***@example.com" in entry.exc_text
    assert "jane@" not in logging.Formatter().format(entry)


def test_a_failed_redaction_withholds_the_message_but_keeps_the_line():
    entry = record("%s %s", "only one argument")  # getMessage() raises TypeError

    assert RedactingFilter().filter(entry) is True
    assert entry.getMessage() == "[log message withheld: redaction failed]"


def test_request_id_defaults_to_a_dash_outside_requests():
    entry = record("from a management command")

    RequestIdFilter().filter(entry)

    assert entry.request_id == "-"


def test_configured_console_handler_adds_the_id_and_redacts():
    """The handler from settings.LOGGING, so the configuration itself is tested."""
    handler = logging.getHandlerByName("console")
    stream = io.StringIO()
    original = handler.setStream(stream)
    token = current_request_id.set("abc123")
    try:
        logging.getLogger("apps.test").warning("Profile saved: phone=%s", "+380501234567")
    finally:
        current_request_id.reset(token)
        handler.setStream(original)

    line = stream.getvalue()
    assert "[abc123]: Profile saved: phone=[redacted]" in line
    assert "380501234567" not in line
