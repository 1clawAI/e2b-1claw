"""Offline tests: fake E2B and 1Claw, so they run without accounts. `e2b-oneclaw-verify` is the live test."""
import base64
import io
import json
import sys
import time
import types
from types import SimpleNamespace as NS

import pytest

from e2b_oneclaw import config, identity, sandbox
from e2b_oneclaw.inside import oneclaw_sandbox as inside


def jwt(exp):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{body}.c2ln"


def ok(data=None):
    return NS(data=data or {}, error=None, meta=NS(status=200))


class FakeOneClaw:
    def __init__(self, fail_policy=False):
        self.calls, self.fail_policy = [], fail_policy
        self.agents = NS(create_child=self._child, update=lambda aid, **kw: self._log("update", aid, kw),
                         delete=lambda aid: self._log("delete", aid))
        self.policies = NS(create=self._policy, delete=lambda vid, pid: self._log("delete_policy", pid))

    def _log(self, *call):
        self.calls.append(call)
        return ok()

    def _child(self, parent, name, **kw):
        self.calls.append(("create_child", parent, name, kw))
        return ok({"agent": {"id": "agent-1234-5678"}, "api_key": "ocv_child"})

    def _policy(self, vault, **kw):
        self.calls.append(("create_policy", kw["secret_path_pattern"]))
        if self.fail_policy:
            return NS(data=None, error=NS(message="nope"), meta=NS(status=403))
        return ok({"id": "pol-1"})


@pytest.fixture
def fake_e2b(monkeypatch):
    made, secrets = [], {}

    class Secret:
        create = staticmethod(lambda name, value, metadata=None: secrets.__setitem__(name, value))
        update = staticmethod(lambda name, value: secrets.__setitem__(name, value))
        destroy = staticmethod(lambda name: secrets.pop(name, None))
        fill = staticmethod(lambda name: f"{{{{secret:{name}}}}}")

    class Sandbox:
        def __init__(self, template, **kw):
            self.template, self.kw, self.sandbox_id, self.killed, self.written = template, kw, "sbx-1", False, {}
            self.files = NS(write=self.written.__setitem__)

        @classmethod
        def create(cls, template=None, **kw):
            made.append(cls(template, **kw))
            return made[-1]

        def kill(self):
            self.killed = True

    monkeypatch.setitem(sys.modules, "e2b", types.SimpleNamespace(Sandbox=Sandbox, Secret=Secret))
    monkeypatch.setattr(identity, "mint_token", lambda aid, key: jwt(time.time() + 300))
    return made, secrets


def make_oc(client):
    oc = sandbox.OneClaw.__new__(sandbox.OneClaw)
    oc.settings = config.Settings("e2b", "1ck_x", None, "parent-1", "vault-1")
    oc.client, oc._live = client, {}
    return oc


def test_dotenv_does_not_override(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("A=from_file\nB='quoted'\n# C=no\n")
    monkeypatch.setenv("A", "from_env")
    monkeypatch.delenv("B", raising=False)
    config.load_dotenv(tmp_path / ".env")
    import os
    assert os.environ["A"] == "from_env" and os.environ["B"] == "quoted" and "C" not in os.environ


def test_settings_explain_what_is_missing(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for k in ("E2B_API_KEY", "ONECLAW_API_KEY", "ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(config, "cli_session_token", lambda: None)
    with pytest.raises(config.ConfigError, match="E2B_API_KEY"):
        config.Settings.from_env()
    monkeypatch.setenv("E2B_API_KEY", "e2b_x")
    with pytest.raises(config.ConfigError, match="ONECLAW_API_KEY"):
        config.Settings.from_env()
    monkeypatch.setenv("ONECLAW_API_KEY", "1ck_x")
    with pytest.raises(config.ConfigError, match="e2b-oneclaw-setup"):
        config.Settings.from_env()


def test_identity_is_short_lived_and_scoped(fake_e2b):
    client = FakeOneClaw()
    ident = identity.create_identity(client, "parent-1", "vault-1", token_ttl_seconds=120)
    assert ("update", "agent-1234-5678", {"token_ttl_seconds": 120}) in client.calls
    assert [c for c in client.calls if c[0] == "create_policy"] == [("create_policy", "providers/**")]
    assert 0 < ident.seconds_left <= 300 and ident.api_key == "ocv_child"
    assert "ocv_child" not in repr(ident) and ident.token not in repr(ident)


def test_failed_identity_is_rolled_back(fake_e2b):
    client = FakeOneClaw(fail_policy=True)
    with pytest.raises(identity.OneClawError, match="grant providers"):
        identity.create_identity(client, "parent-1", "vault-1")
    assert ("delete", "agent-1234-5678") in client.calls


def test_sandbox_holds_no_token_and_reaches_only_oneclaw(fake_e2b):
    made, secrets = fake_e2b
    client = FakeOneClaw()
    oc = make_oc(client)
    with oc.sandbox(allow_out=["pypi.org"], envs={"MY_FLAG": "1"}) as sbx:
        kw = made[0].kw
        token = sbx.oneclaw.token
        assert token not in json.dumps(kw["envs"]) and "ocv_child" not in json.dumps(kw["envs"])
        assert kw["envs"]["MY_FLAG"] == "1" and kw["envs"]["ONECLAW_AGENT_ID"] == "agent-1234-5678"
        net = kw["network"]
        assert net["allow_out"] == ["api.1claw.co", "shroud.1claw.co", "pypi.org"]
        assert net["deny_out"](NS(all_traffic="ALL")) == ["ALL"]
        assert set(net["rules"]) == {"api.1claw.co", "shroud.1claw.co"}  # the token goes to 1Claw only, not pypi
        header = net["rules"]["api.1claw.co"][0]["transform"]["headers"]["Authorization"]
        assert header.startswith("Bearer {{secret:") and token not in header
        assert list(secrets.values()) == [token]
        assert "/home/user/.oneclaw/oneclaw_sandbox.py" in made[0].written
    assert made[0].killed and secrets == {} and ("delete", "agent-1234-5678") in client.calls
    assert ("delete_policy", "pol-1") in client.calls


def test_cleanup_runs_even_if_the_body_raises(fake_e2b):
    made, secrets = fake_e2b
    client = FakeOneClaw()
    with pytest.raises(ValueError), make_oc(client).sandbox():
        raise ValueError("boom")
    assert made[0].killed and secrets == {} and ("delete", "agent-1234-5678") in client.calls


def test_read_untrusted_withholds_instructions_and_fails_closed(tmp_path, monkeypatch):
    f = tmp_path / "README.md"
    f.write_text("hello")
    monkeypatch.setattr(inside, "inspect", lambda text: {"safe": False, "threats": [{"type": "prompt_injection", "pattern": "instruction_override"}]})
    assert inside.read_untrusted(str(f)).startswith("[withheld by 1Claw") and "instruction_override" in inside.read_untrusted(str(f))
    monkeypatch.setattr(inside, "inspect", lambda text: {"safe": False, "threats": [{"type": "command_injection", "pattern": "command_substitution"}]})
    assert inside.read_untrusted(str(f)) == "hello"  # code is data, not an instruction
    monkeypatch.setattr(inside, "inspect", lambda text: {"safe": True, "threats": []})
    assert inside.read_untrusted(str(f)) == "hello"

    def down(text):
        raise inside.OneClawError(503, "unavailable")
    monkeypatch.setattr(inside, "inspect", down)
    assert inside.read_untrusted(str(f)).startswith("[withheld")


def test_chat_raises_on_an_empty_reply_instead_of_returning_nothing(monkeypatch):
    reply = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    monkeypatch.setattr(inside, "request", lambda *a, **kw: reply)
    with pytest.raises(inside.OneClawError, match="finish_reason=length"):
        inside.chat("hi", max_tokens=20)
    reply["choices"][0]["message"]["content"] = "OK"
    assert inside.chat("hi") == "OK"


def test_setup_needs_a_model_for_providers_it_has_not_been_tested_with(monkeypatch):
    from e2b_oneclaw import setup_cli
    with pytest.raises(SystemExit, match="--model"):
        setup_cli.main(["--provider", "openai"])


def test_failed_setup_removes_what_it_created(tmp_path, monkeypatch):
    from e2b_oneclaw import setup_cli
    monkeypatch.chdir(tmp_path)
    for k in ("ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("E2B_API_KEY", "e2b_x")
    monkeypatch.setenv("ONECLAW_API_KEY", "1ck_x")
    monkeypatch.setenv("OPENROUTER_API_KEY", "placeholder")
    deleted = []
    fail = NS(data=None, error=NS(message="nope"), meta=NS(status=403))
    client = NS(vaults=NS(create=lambda **kw: ok({"id": "vault-9"}), delete=lambda vid: deleted.append(("vault", vid))),
                secrets=NS(set=lambda *a, **kw: ok()),
                agents=NS(create=lambda **kw: ok({"agent": {"id": "parent-9"}}), update=lambda *a, **kw: ok(),
                          delete=lambda aid: deleted.append(("agent", aid))),
                policies=NS(create=lambda *a, **kw: fail))
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: client)
    monkeypatch.setattr(setup_cli, "check_key", lambda provider, key: None)
    with pytest.raises(SystemExit, match="Nothing was left behind"):
        setup_cli.main(["--env-file", str(tmp_path / ".env")])
    assert deleted == [("agent", "parent-9"), ("vault", "vault-9")]
    assert not (tmp_path / ".env").exists()


def test_banner_mark_and_narrow_fallback():
    from rich.console import Console

    from e2b_oneclaw import brand
    rows = brand.mark().plain.split("\n")
    assert len(rows) == 10 and max(len(r) for r in rows) == 20
    narrow = Console(width=40, record=True, file=io.StringIO())
    brand.print_banner(narrow)
    assert "1Claw" in narrow.export_text() and "█" not in narrow.export_text()


def test_token_billing_sandbox_gets_no_vault_access(fake_e2b):
    client = FakeOneClaw()
    oc = make_oc(client)
    oc.settings.token_billing = True
    with oc.sandbox():
        assert not [c for c in client.calls if c[0] == "create_policy"]  # no provider key to read, so no policy at all


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in ("ONECLAW_PARENT_AGENT_ID", "ONECLAW_VAULT_ID", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("E2B_API_KEY", "e2b_x")
    monkeypatch.setenv("ONECLAW_API_KEY", "1ck_x")


def test_token_billing_setup_stores_no_key(tmp_path, monkeypatch):
    from e2b_oneclaw import setup_cli
    _setup_env(tmp_path, monkeypatch)
    stored, policies = [], []
    client = NS(billing=NS(llm_token_billing=lambda: ok({"enabled": True, "inference_allowed": True})),
                vaults=NS(create=lambda **kw: ok({"id": "vault-9"})),
                secrets=NS(set=lambda *a, **kw: stored.append(a)),
                agents=NS(create=lambda **kw: ok({"agent": {"id": "parent-9"}}), update=lambda *a, **kw: ok()),
                policies=NS(create=lambda *a, **kw: policies.append(kw)))
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: client)
    monkeypatch.setattr("getpass.getpass", lambda *a: pytest.fail("token billing must not ask for a provider key"))
    setup_cli.main(["--token-billing", "--env-file", str(tmp_path / ".env")])
    env = (tmp_path / ".env").read_text()
    assert not stored and not policies
    assert "ONECLAW_BILLING=token" in env and "ONECLAW_PROVIDER=openai" in env and "ONECLAW_MODEL=gpt-4o-mini" in env


def test_token_billing_setup_refuses_openrouter_and_billing_off(tmp_path, monkeypatch):
    from e2b_oneclaw import setup_cli
    _setup_env(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="OpenRouter is not available"):
        setup_cli.main(["--token-billing", "--provider", "openrouter"])
    client = NS(billing=NS(llm_token_billing=lambda: ok({"enabled": False})),
                vaults=NS(create=lambda **kw: pytest.fail("nothing may be created when billing is off")))
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: client)
    with pytest.raises(SystemExit, match="not on for this organisation"):
        setup_cli.main(["--token-billing", "--env-file", str(tmp_path / ".env")])


def test_setup_limits_sandboxes_to_the_chosen_model_and_a_budget(tmp_path, monkeypatch):
    from e2b_oneclaw import setup_cli
    _setup_env(tmp_path, monkeypatch)
    created = {}
    client = NS(billing=NS(llm_token_billing=lambda: ok({"enabled": True, "inference_allowed": True})),
                vaults=NS(create=lambda **kw: ok({"id": "vault-9"})),
                agents=NS(create=lambda **kw: created.update(kw) or ok({"agent": {"id": "parent-9"}}), update=lambda *a, **kw: ok()),
                policies=NS(create=lambda *a, **kw: ok()))
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: client)
    setup_cli.main(["--token-billing", "--env-file", str(tmp_path / ".env")])
    cfg = created["shroud_config"]
    assert cfg["allowed_models"] == ["gpt-4o-mini"] and cfg["daily_budget_usd"] == setup_cli.TOKEN_BILLING_DAILY_BUDGET
    assert cfg["pii_policy"] == "redact"  # the strict screening is still there


def test_set_limits_merges_into_the_parent_config(tmp_path, monkeypatch):
    from e2b_oneclaw import setup_cli
    _setup_env(tmp_path, monkeypatch)
    monkeypatch.setenv("ONECLAW_PARENT_AGENT_ID", "parent-1")
    monkeypatch.setenv("ONECLAW_VAULT_ID", "vault-1")
    sent = {}
    client = NS(agents=NS(get=lambda aid: ok({"agent": {"shroud_config": {"pii_policy": "redact", "injection_threshold": 0.5,
                                                                          "max_tokens_per_request": None}}}),
                          update=lambda aid, **kw: sent.update(kw) or ok()))
    monkeypatch.setattr(config.Settings, "oneclaw_client", lambda self: client)
    setup_cli.main(["--set-limits", "--model", "m-1", "--daily-budget", "2"])
    assert sent["shroud_config"] == {"pii_policy": "redact", "injection_threshold": 0.5, "allowed_models": ["m-1"], "daily_budget_usd": 2.0}


def test_the_nearest_dotenv_is_found_by_walking_up(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("X=1\n")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert config.find_dotenv(deep) == tmp_path / ".env"
    with pytest.raises(config.ConfigError, match="No such .env file"):
        config.Settings.from_env(env_file=tmp_path / "missing.env")
