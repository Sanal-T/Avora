import asyncio
from types import SimpleNamespace

from starlette.requests import Request

from app import main


def test_error_alert_omits_parameters_and_tracebacks(monkeypatch, caplog):
    sent = []
    monkeypatch.setattr(main.settings, "error_webhook_url", "https://example.invalid")
    monkeypatch.setattr(main.urllib.request, "urlopen", lambda req, timeout: sent.append(req.data))
    request = Request({"type": "http", "method": "GET", "path": "/api/secret-value",
                       "route": SimpleNamespace(path="/api/{id}")})
    response = asyncio.run(main.global_unhandled_exception_handler(request, ValueError("secret-value")))
    assert response.status_code == 500
    assert len(sent) == 1 and b"ValueError" in sent[0]
    assert b"secret-value" not in sent[0] + response.body + caplog.text.encode()
