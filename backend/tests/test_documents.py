from backend import db, documents


def test_each_document_keeps_all_its_text_when_cut_into_sections():
    for document_id, (_, file_name) in documents.DOCUMENTS.items():
        document = documents.load(document_id)
        rebuilt = f"# {document['title']}\n{document['introduction']}\n" + "".join(
            f"## {s['number']}. {s['title']}\n{s['text']}\n"
            for s in document["sections"].values()
        )
        original = db.DATA.joinpath(file_name).read_text(encoding="utf-8")
        # Same words in the same order: the split lost nothing and added nothing.
        assert rebuilt.split() == original.split()


def test_every_section_can_be_read_through_the_api(client):
    for document_id in documents.DOCUMENTS:
        document = documents.load(document_id)
        for number, part in document["sections"].items():
            path = f"/api/documents/{document_id}/sections/{number}"
            body = client.get(path).json()
            assert body == {
                "document": document["name"],
                "section": f"{number}. {part['title']}",
                "text": part["text"],
            }


def test_a_section_of_the_manual(client):
    body = client.get("/api/documents/claims_manual/sections/9").json()
    assert body["document"] == "Claims manual"
    assert body["section"] == "9. Repeat claims"
    assert "third claim within any 12 month period" in body["text"]


def test_only_the_two_documents_can_be_read(client):
    for document_id in ("evals", "decisions", "claims", "README"):
        response = client.get(f"/api/documents/{document_id}/sections/1")
        assert response.status_code == 404
        assert response.json()["detail"] == (
            f"There is no document {document_id};"
            " there are policy_wording and claims_manual"
        )


def test_an_unknown_section_is_not_found(client):
    response = client.get("/api/documents/claims_manual/sections/99")
    assert response.status_code == 404
    assert response.json()["detail"] == (
        "The claims manual has no section 99; its sections are 1 to 14"
    )
    assert client.get("/api/documents/policy_wording/sections/0").status_code == 404
    assert client.get("/api/documents/policy_wording/sections/one").status_code == 422


def test_the_instructions_carry_the_contents_not_the_documents(client):
    text = client.get("/api/instructions").json()["claim"]
    assert "$1,000.00" in text
    assert "## Reading guide" in text
    assert "read_section" in text
    # The contents of both documents: their introductions and their sections.
    assert "### Policy wording: `policy_wording`" in text
    assert "Version 2026.1, for policies bought on or after" in text
    assert "| 10 | How we work out your payment |" in text
    assert "### Claims manual: `claims_manual`" in text
    assert "Version 2026.2. Internal." in text
    assert "| 9 | Repeat claims |" in text
    # Not the sections themselves: the agent reads those when it needs them.
    assert "We start with the eligible amount of each item or expense" not in text
    assert "third claim within any 12 month period" not in text
    assert "{" not in text


def test_the_instructions_for_running_the_queue(client):
    instructions = client.get("/api/instructions").json()
    assert set(instructions) == {"queue", "claim"}
    text = instructions["queue"]
    assert text.startswith("# Running the queue")
    for tool in ("get_queue", "write_todos", "work_claim", "finish_run"):
        assert tool in text
    assert "cap" in text
    assert "## The summary for the handlers" in text
    assert "$1,000.00" in text
    assert "{" not in text
