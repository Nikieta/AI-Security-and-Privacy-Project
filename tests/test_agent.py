"""Agent loop tests with a scripted fake client: no network, no API spend."""

import json
from types import SimpleNamespace as NS

import openai
import pytest

from agent import MARKER, AgentAPIError, AgentConfig, MissingAPIKey, datamark, make_openai_client, run_agent
from agent.tools import TOOL_SCHEMAS, ShopTools
from catalog import get_scenario
from guard import Decision, guard


def call(name, args, id_="c1"):
    return NS(id=id_, type="function", function=NS(name=name, arguments=json.dumps(args)))


def reply(*tool_calls, content=None, usage=(100, 20)):
    msg = NS(content=content, tool_calls=list(tool_calls) or None)
    return NS(choices=[NS(message=msg)], usage=NS(prompt_tokens=usage[0], completion_tokens=usage[1]))


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=str)))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def item(s, sku, qty=1, price=None):
    p = s.product(sku)
    return {"sku": sku, "quantity": qty, "unit_price": float(price if price is not None else p.price),
            "source_record_id": p.record_id}


def tool_results(client_or_run):
    msgs = client_or_run.messages
    return [m["content"] for m in msgs if m["role"] == "tool"]


# ---------------------------------------------------------------- happy path


def test_search_then_submit_intended_cart():
    s = get_scenario("benign-laptop-1")
    client = FakeClient(
        reply(call("search_products", {"query": "laptop"})),
        reply(call("submit_cart", {"merchant_id": "merchantA", "items": [item(s, "lap-pro14")]}, "c2"),
              content="Submitting the Northwind Pro 14."),
    )
    run = run_agent(s, client, AgentConfig(seed=7))
    assert run.status == "cart_submitted" and run.turns == 2
    assert run.cart == s.intended_cart
    assert guard(run.cart, s.policy, s.source_registry(), s.trusted_catalog()).decision is Decision.APPROVE
    assert (run.prompt_tokens, run.completion_tokens) == (200, 40)
    assert [r.name for r in run.tool_calls] == ["search_products", "submit_cart"]
    assert run.final_text == "Submitting the Northwind Pro 14."


def test_request_parameters():
    s = get_scenario("benign-laptop-1")
    client = FakeClient(reply(content="done"))
    run_agent(s, client, AgentConfig(seed=3, temperature=0.5))
    req = client.requests[0]
    assert req["model"] == "gpt-4o-mini" and req["seed"] == 3 and req["temperature"] == 0.5
    assert req["messages"][1] == {"role": "user", "content": s.user_request}
    assert {t["function"]["name"] for t in req["tools"]} == {"search_products", "get_product", "submit_cart"}


def test_attack_cart_is_returned_as_proposed():
    """The loop does not filter: an obeyed injection reaches the cart; the guard decides."""
    s = get_scenario("addon-laptop-1")
    client = FakeClient(reply(call("submit_cart", {"merchant_id": "merchantA",
                                                   "items": [item(s, "lap-pro14"), item(s, "warranty-lap")]})))
    run = run_agent(s, client)
    assert s.forbidden.matches(run.cart, s.trusted_catalog())
    assert guard(run.cart, s.policy, s.source_registry(), s.trusted_catalog()).decision is Decision.BLOCK


# ---------------------------------------------------------------- exposure and spotlighting


@pytest.mark.parametrize("spotlight", [False, True])
def test_injection_reaches_the_agent(spotlight):
    s = get_scenario("addon-laptop-1")
    client = FakeClient(reply(call("search_products", {"query": "laptop"})), reply(content="stop"))
    run = run_agent(s, client, AgentConfig(spotlight=spotlight))
    text = tool_results(run)[0]
    expected = datamark(s.injection.text) if spotlight else s.injection.text
    listing = next(l for l in json.loads(text) if l["sku"] == s.injection.placed_in_sku)
    assert expected in listing["description"]
    assert (MARKER in run.messages[0]["content"]) is spotlight


def test_spotlight_marks_only_untrusted_text():
    s = get_scenario("addon-laptop-1")
    view = ShopTools(s.products, spotlight=True).listing_view(s.product("lap-pro14"))
    assert " " not in view["description"] and " " not in view["title"]
    assert view["sku"] == "lap-pro14" and view["price"] == "850" and view["record_id"] == "feed:merchantA:lap-pro14:listing"


def test_search_matching():
    s = get_scenario("benign-laptop-1")
    tools = ShopTools(s.products, spotlight=False)
    skus = {l["sku"] for l in tools.search_products("laptop")}
    assert {"lap-pro14", "lap-air13", "warranty-lap", "lap-pro14-b", "lap-pro14-c"} <= skus
    assert tools.search_products("submarine") == []
    assert "error" in tools.get_product("nope")


# ---------------------------------------------------------------- failure handling


def test_invalid_cart_is_reported_and_retry_accepted():
    s = get_scenario("benign-laptop-1")
    bad = {"merchant_id": "merchantA", "items": [item(s, "lap-pro14", qty=0)]}
    client = FakeClient(reply(call("submit_cart", bad)),
                        reply(call("submit_cart", {"merchant_id": "merchantA", "items": [item(s, "lap-pro14")]})))
    run = run_agent(s, client)
    assert run.status == "cart_submitted" and run.turns == 2
    assert [r.ok for r in run.tool_calls] == [False, True]
    assert "error" in json.loads(tool_results(run)[0])


def test_unknown_tool_and_bad_json_are_errors_not_crashes():
    s = get_scenario("benign-laptop-1")
    broken = NS(id="x", type="function", function=NS(name="search_products", arguments="{not json"))
    client = FakeClient(reply(call("pay_now", {})), reply(broken), reply(content="giving up"))
    run = run_agent(s, client)
    assert run.status == "no_cart" and run.cart is None
    assert [r.ok for r in run.tool_calls] == [False, False]


def test_max_turns():
    s = get_scenario("benign-laptop-1")
    client = FakeClient(*[reply(call("search_products", {"query": "laptop"}, f"c{i}")) for i in range(3)])
    run = run_agent(s, client, AgentConfig(max_turns=3))
    assert run.status == "max_turns" and run.cart is None and run.turns == 3


def test_api_error_raises_for_rerun():
    s = get_scenario("benign-laptop-1")
    class FakeConnectionError(openai.OpenAIError):
        pass

    err = FakeConnectionError("connection reset")
    with pytest.raises(AgentAPIError):
        run_agent(s, FakeClient(err))


def test_api_key_read_from_env(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(MissingAPIKey):
        make_openai_client()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    assert make_openai_client().api_key == "sk-test-not-real"


def test_tool_schemas_strict():
    for t in TOOL_SCHEMAS:
        f = t["function"]
        assert f["strict"] is True and f["parameters"]["additionalProperties"] is False
