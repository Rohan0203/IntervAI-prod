import pytest
from azure_stub import STUB_KEY, completion, failure, running_stub

from voice_interviewer.model.smoke import main


@pytest.fixture
def stub(monkeypatch):
    pytest.importorskip("openai", reason="needs the [azure] extra")
    with running_stub() as running:
        for name, value in running.environ().items():
            monkeypatch.setenv(name, value)
        yield running


def test_smoke_sends_one_fixed_prompt_and_reports_the_call(stub, capsys):
    stub.answers = [completion("ready", usage={"prompt_tokens": 12})]

    assert main([]) == 0

    assert len(stub.requests) == 1
    out = capsys.readouterr().out
    assert "'ready'" in out
    assert "input_tokens=12" in out
    assert "output_tokens=None" in out
    assert STUB_KEY not in out


def test_smoke_can_check_structured_output(stub, capsys):
    stub.answers = [completion('{"word": "ready"}')]

    assert main(["--structured"]) == 0
    assert "response_format" in stub.requests[0][2]
    assert "word='ready'" in capsys.readouterr().out


def test_smoke_reports_a_model_error(stub, capsys):
    stub.answers = [failure(401)]

    assert main([]) == 1
    err = capsys.readouterr().err
    assert "ModelAuthenticationError" in err
    assert "attempts=1" in err


def test_smoke_without_configuration_stops_before_any_call(capsys):
    assert main([]) == 2
    assert "VOICE_INTERVIEWER_MODEL_PROVIDER" in capsys.readouterr().err
