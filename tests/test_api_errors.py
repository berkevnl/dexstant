import io
import json
import urllib.error

import pytest

from dexstant import api_models
from dexstant.steps import ModelError


@pytest.mark.parametrize("code, body, expected", [
    (401, {"error": {"message": "invalid x-api-key"}}, "API anahtarı geçersiz"),
    (400, [{"error": {"message": "API key not valid. Please pass a valid API key."}}], "API anahtarı geçersiz"),
    (400, [{"error": {"message": "Unknown name"}}], "istek kabul edilmedi (400). Unknown name"),
    (429, {"error": {"message": "slow down"}}, "kullanım sınırı doldu"),
    (500, [], "sunucu hatası"),
])
def test_errors_say_what_is_wrong(monkeypatch, code, body, expected):
    def fail(*a, **k):
        raise urllib.error.HTTPError("https://x", code, "", {}, io.BytesIO(json.dumps(body).encode()))
    monkeypatch.setattr(api_models.urllib.request, "urlopen", fail)
    with pytest.raises(ModelError, match=__import__("re").escape(expected)):
        api_models._post("https://x", {}, {}, 1)
