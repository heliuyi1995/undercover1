"""The policy wording and the claims manual, served one section at a time.

A claims handler does not reread the whole manual for every claim: they look up
the sections they need. The agent works the same way. The backend cuts each
document at its `## ` headings, so `## 9. Repeat claims` becomes section 9.
"""

from typing import Any

from backend import db

# The only documents anyone can read through the API, by the id the agent uses.
# It is a fixed list rather than a file name taken from the request, so no
# request can ever reach another file in data/, such as the answer key in evals/.
DOCUMENTS = {
    "policy_wording": ("Policy wording", "policy_wording.md"),
    "claims_manual": ("Claims manual", "claims_manual.md"),
}


def load(document_id: str) -> dict[str, Any]:
    """Return one of the DOCUMENTS cut into its introduction and sections."""
    name, file_name = DOCUMENTS[document_id]
    text = (db.DATA / file_name).read_text(encoding="utf-8")
    # Everything before the first "## " heading is the title and the introduction.
    head, *parts = text.split("\n## ")
    title, _, introduction = head.partition("\n")
    sections = {}
    for part in parts:
        # "9. Repeat claims\nBefore deciding..." -> number 9, its title, its text
        heading, _, body = part.partition("\n")
        number, _, section_title = heading.partition(". ")
        sections[int(number)] = {
            "number": int(number),
            "title": section_title.strip(),
            "text": body.strip(),
        }
    return {
        "name": name,
        "title": title.removeprefix("# ").strip(),
        "introduction": introduction.strip(),
        "sections": sections,
    }


def contents() -> str:
    """Write the contents of both documents as Markdown, for the instructions.

    The agent sees each document's introduction and a table of its sections, so
    it knows what it can look up. The contents are built from the documents'
    own headings, so they change when the documents change.
    """
    blocks = []
    for document_id in DOCUMENTS:
        document = load(document_id)
        rows = [
            f"| {s['number']} | {s['title']} |" for s in document["sections"].values()
        ]
        blocks.append(
            f"### {document['name']}: `{document_id}`\n\n"
            f"{document['introduction']}\n\n"
            "| Section | Title |\n|---|---|\n" + "\n".join(rows)
        )
    return "\n\n".join(blocks)
