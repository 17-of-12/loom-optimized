"""Tests for tools.probe.cli -- dry-run plans without network, live runs
against the local stub server."""
from __future__ import annotations

import json

import pytest

from tools.probe import cli, separation


def _no_network(monkeypatch):
    """Any urlopen call fails the test: dry-run must not touch the network."""
    def boom(*args, **kwargs):
        raise AssertionError("dry run must not touch the network")
    monkeypatch.setattr("urllib.request.urlopen", boom)


def test_acceptance_command_dry_run_separation_no_network(monkeypatch,
                                                          capsys):
    """Exactly: python3 -m tools.probe.cli --dry-run --mode separation"""
    _no_network(monkeypatch)
    rc = cli.main(["--dry-run", "--mode", "separation"])
    assert rc == 0
    out = capsys.readouterr().out
    plan = json.loads(out)
    assert plan["mode"] == "separation"
    # the plan names every step and every threshold
    assert plan["thresholds"]["speedup_required"] == 3.0
    assert plan["thresholds"]["max_rel_spread"] == 0.25
    assert plan["thresholds"]["gap_s"] == 30.0
    assert "prompt_sha256" in plan["prompt"]
    assert separation.SEPARATED in plan["rule"]
    assert separation.NOT_SEPARATED in plan["rule"]
    assert separation.INCONCLUSIVE in plan["rule"]


@pytest.mark.parametrize("mode", ["residency", "separation", "sweep"])
def test_dry_run_all_modes_no_network(monkeypatch, capsys, mode):
    _no_network(monkeypatch)
    rc = cli.main(["--dry-run", "--mode", mode,
                   "--base-url", "http://127.0.0.1:8402",
                   "--model", "m1", "--session", "agent-1"])
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["mode"] == mode
    if mode == "sweep":
        assert plan["depths"] == [2048, 4096, 8192]
        assert len(plan["per_depth"]) == 3


def test_dry_run_sweep_custom_depths(monkeypatch, capsys):
    _no_network(monkeypatch)
    rc = cli.main(["--dry-run", "--mode", "sweep", "--depths", "1024, 2048"])
    assert rc == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["depths"] == [1024, 2048]


def test_dry_run_bad_depths(monkeypatch):
    _no_network(monkeypatch)
    assert cli.main(["--dry-run", "--mode", "sweep", "--depths", "abc"]) == 2
    assert cli.main(["--dry-run", "--mode", "sweep", "--depths", ""]) == 2


def test_live_run_requires_arguments(capsys):
    assert cli.main(["--mode", "residency"]) == 2
    assert cli.main(["--mode", "residency",
                     "--base-url", "http://127.0.0.1:1"]) == 2
    assert cli.main(["--mode", "separation",
                     "--base-url", "http://127.0.0.1:1",
                     "--model", "m1"]) == 2  # needs --session


def test_live_residency_success(make_server, capsys):
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200,
                                        {"data": [{"id": "m1", "n": 1}]})})
    rc = cli.main(["--mode", "residency", "--base-url", srv.base_url,
                   "--model", "m1", "--timeout-s", "5"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["resident"] is True
    assert out["entry"] == {"id": "m1", "n": 1}


def test_live_residency_timeout_exits_2(make_server, capsys):
    srv = make_server({"/v1/models":
                       lambda m, b, h: (200, {"data": []})})
    rc = cli.main(["--mode", "residency", "--base-url", srv.base_url,
                   "--model", "m1", "--timeout-s", "0.3"])
    assert rc == 2
    assert "not resident" in capsys.readouterr().err


def test_live_separation_proves_residency_first(make_server, capsys):
    """No completion probe may be issued unless residency was proven."""
    order = []

    def models_route(m, b, h):
        order.append("models")
        return (200, {"data": [{"id": "m1"}]})

    def completions(m, b, h):
        order.append("completions")
        return (200, [
            (0.0, {"choices": [{"delta": {"content": "ok"}}]}),
            (0.0, {"choices": [],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 1}}),
        ])

    srv = make_server({"/v1/models": models_route,
                       "/v1/chat/completions": completions})
    rc = cli.main(["--mode", "separation", "--base-url", srv.base_url,
                   "--model", "m1", "--session", "agent-1",
                   "--gap-s", "0", "--timeout-s", "5", "--depth", "128"])
    assert rc == 0
    assert order[0] == "models"  # residency before any completion
    assert order.count("completions") == 3  # cold, immediate, gap
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] in separation.VERDICTS
    assert out["thresholds"]["speedup_required"] == 3.0
    assert out["rel_spread"] is not None  # spread always reported
    # all three completions carried the same session header
    comp = [r for r in srv.requests if r["path"] == "/v1/chat/completions"]
    assert len(comp) == 3
    assert all(r["headers"]["x-loom-session"] == "agent-1" for r in comp)
    bodies = [r["body"]["messages"][0]["content"] for r in comp]
    assert bodies[0] == bodies[1] == bodies[2]  # one prompt, three times


def test_live_separation_skipped_when_never_resident(make_server, capsys):
    order = []

    def completions(m, b, h):
        order.append("completions")
        return (200, [(0.0, {"choices": [{"delta": {"content": "ok"}}]})])

    srv = make_server({"/v1/models": lambda m, b, h: (200, {"data": []}),
                       "/v1/chat/completions": completions})
    rc = cli.main(["--mode", "separation", "--base-url", srv.base_url,
                   "--model", "m1", "--session", "agent-1",
                   "--gap-s", "0", "--timeout-s", "0.3"])
    assert rc == 2
    assert order == []  # zero completion probes at a non-resident service


def test_make_probe_prompt_unique_per_salt_stable_within():
    a1 = cli.make_probe_prompt(1024, "salt-a")
    a2 = cli.make_probe_prompt(1024, "salt-a")
    b1 = cli.make_probe_prompt(1024, "salt-b")
    assert a1 == a2          # deterministic within a run
    assert a1 != b1          # fresh per run: no inherited cache entries
    assert "salt-a" in a1
