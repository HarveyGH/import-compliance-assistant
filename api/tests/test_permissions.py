"""Who may see which evaluation data. These rules are enforced on the server."""

from api import evaldata

TRACE_FIELDS = ["retrieved", "toolsCalled", "correctness", "faithfulness", "expected"]


def ids(response) -> list[str]:
    return [case["id"] for case in response.json()["cases"]]


# ---------- /api/cases ----------
def test_cases_needs_a_login(client):
    assert client.get("/api/cases").status_code == 401


def test_the_developer_gets_every_question_with_its_trace(client, developer_headers):
    response = client.get("/api/cases", headers=developer_headers)
    assert response.status_code == 200
    assert ids(response) == ["doc1", "doc2", "c22", "c39"]
    assert response.json()["cases"][0]["retrieved"] == ["[guide.md] retrieved text"]


def test_a_customer_gets_the_document_questions_and_their_own_only(client, customer22_headers):
    response = client.get("/api/cases", headers=customer22_headers)
    assert response.status_code == 200
    assert ids(response) == ["doc1", "doc2", "c22"]  # never c39, another customer's question


def test_a_customer_receives_no_trace_answers_key_or_scores(client, customer22_headers):
    for case in client.get("/api/cases", headers=customer22_headers).json()["cases"]:
        for field in TRACE_FIELDS:
            assert not case[field], f"{case['id']} still has {field}"
        assert case["answer"]  # the answer itself is still there


# ---------- /api/eval ----------
def test_eval_needs_a_login(client):
    assert client.get("/api/eval").status_code == 401


def test_a_customer_is_forbidden_from_eval(client, customer22_headers):
    response = client.get("/api/eval", headers=customer22_headers)
    assert response.status_code == 403


def test_the_developer_gets_all_eval_data(client, developer_headers):
    response = client.get("/api/eval", headers=developer_headers)
    assert response.status_code == 200
    assert len(response.json()["cases"]) == 4


# ---------- No data exported yet ----------
def test_missing_export_gives_503(client, developer_headers, monkeypatch, tmp_path):
    monkeypatch.setattr(evaldata, "EVAL_JSON", str(tmp_path / "missing.json"))
    response = client.get("/api/cases", headers=developer_headers)
    assert response.status_code == 503
    assert "export_web_data.py" in response.json()["detail"]
