import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from direct_module.errors import ModuleError
from direct_module.yandex_common import YandexTransport
from direct_module.yandex_live4 import DirectLive4
from direct_module.yandex_v5 import DirectV5


def test_queued_reports_repeat_the_same_specification():
    requests = []
    delays = []
    responses = iter(
        [
            httpx.Response(201, headers={"retryIn": "2"}),
            httpx.Response(202, headers={"retryIn": "3"}),
            httpx.Response(200, text="Date\tCost\n2026-11-24\t10001000\n"),
        ]
    )

    def handler(request):
        requests.append(request)
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        yandex = DirectV5(YandexTransport(http), pause=delays.append)
        day = date(2026, 11, 24)
        assert yandex.spending("test-token", "client", day, day, "excluded") == {
            day: Decimal("10.001"),
        }

    assert delays == [2, 3]
    assert requests[0].url == "https://api.direct.yandex.com/json/v501/reports"
    assert all(request.content == requests[0].content for request in requests)
    assert all(request.headers["Client-Login"] == "client" for request in requests)


def test_direct_balance_keeps_real_zero_and_requires_shared_account_selection():
    calls = []

    def handler(request):
        params = json.loads(request.content)["param"]
        calls.append(params)
        rows = [
            {"Login": "alpha", "AccountID": 1, "Currency": "RUB", "Amount": 0},
            {"Login": "alpha", "AccountID": 2, "Currency": "RUB", "Amount": 125.01},
        ]
        if params.get("SelectionCriteria") == {"AccountIDS": [1]}:
            rows = rows[:1]
        return httpx.Response(200, json={"data": {"Accounts": rows}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        yandex = DirectLive4(YandexTransport(http))
        with pytest.raises(ModuleError, match="несколько общих счетов") as error:
            yandex.balance("test-token", "alpha", agency=False)
        assert error.value.code == "ambiguous_shared_account"
        assert yandex.balance("test-token", "alpha", agency=False, account_id=1).amount == 0
    assert calls == [{"Action": "Get"}, {"Action": "Get", "SelectionCriteria": {"AccountIDS": [1]}}]


def test_daily_statistics_with_goals_and_reordered_columns():
    requests = []
    replies = iter([
        httpx.Response(202, headers={"retryIn": "0"}),
        httpx.Response(
            200,
            text=(
                "Date\tImpressions\tClicks\tCost\tConversions_42_LC\tConversions_21_LC\n"
                "2026-11-24\t122\t14\t12345001\t0\t--\n"
                "2026-11-22\t30\t3\t0\t1\t2\n"
            ),
        ),
    ])

    def handler(request):
        requests.append(request)
        return next(replies)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        direct = DirectV5(YandexTransport(http), pause=lambda _: None)
        rows = direct.statistics(
            "test-token", "client", date(2026, 11, 22), date(2026, 11, 24),
            "included", goals=(21, 42), attribution="LC",
        )

    assert requests[0].content == requests[1].content
    assert requests[0].headers["returnMoneyInMicros"] == "true"
    params = json.loads(requests[0].content)["params"]
    assert params["Goals"] == [21, 42]
    assert params["AttributionModels"] == ["LC"]
    assert params["IncludeVAT"] == "YES"
    assert [row.day.day for row in rows] == [22, 24]
    assert (rows[1].impressions, rows[1].clicks, rows[1].cost) == (
        122, 14, Decimal("12.345001"),
    )
    assert rows[1].conversions == {"Conversions_21_LC": None, "Conversions_42_LC": 0}


def test_daily_statistics_default_conversion_and_vat_excluded():
    def handler(request):
        params = json.loads(request.content)["params"]
        assert params["IncludeVAT"] == "NO"
        assert "Goals" not in params
        assert "AttributionModels" not in params
        assert "Client-Login" not in request.headers
        return httpx.Response(
            200, text="Date\tImpressions\tClicks\tCost\tConversions\n2026-11-24\t0\t0\t0\t0\n"
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        direct = DirectV5(YandexTransport(http))
        day = date(2026, 11, 24)
        rows = direct.statistics("test-token", None, day, day, "excluded")

    assert rows[0].conversions == {"Conversions": 0}
    assert rows[0].cost == Decimal(0)


@pytest.mark.parametrize(
    ("response", "code", "retry_after"),
    [
        (httpx.Response(201, headers={"retryIn": "30"}), "report_pending", 30),
        (httpx.Response(401, json={"error": {"error_code": 53}}), "yandex_auth", None),
        (
            httpx.Response(
                200,
                text="Date\tImpressions\tClicks\tCost\tConversions\n2026-11-24\t1\t2\t3\t4\n"
                     "2026-11-24\t1\t2\t3\t4\n",
            ),
            "invalid_yandex_response",
            None,
        ),
    ],
)
def test_daily_statistics_rejects_unavailable_or_invalid_report(response, code, retry_after):
    def pause(_):
        pytest.fail("The report should return an error without waiting.")

    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as http:
        direct = DirectV5(YandexTransport(http), pause=pause)
        day = date(2026, 11, 24)
        with pytest.raises(ModuleError) as error:
            direct.statistics("test-token", "client", day, day, "excluded")

    assert error.value.code == code
    assert error.value.retry_after_seconds == retry_after
