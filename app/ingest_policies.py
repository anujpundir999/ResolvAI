import argparse
import re
from pathlib import Path

import chromadb
from chromadb.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICIES_DIR = PROJECT_ROOT / "policies"
CHROMA_DIR = PROJECT_ROOT / "chroma_db"
COLLECTION_NAME = "helpdesk_policies"
SECTION_HEADING = re.compile(r"^##[ \t]+(.+)$", re.MULTILINE)


def open_policy_collection(db_path: Path = CHROMA_DIR) -> chromadb.Collection:
    client = chromadb.PersistentClient(
        path=str(db_path), settings=Settings(anonymized_telemetry=False)
    )
    return client.get_or_create_collection(name=COLLECTION_NAME)


def ingest_policies(
    collection: chromadb.Collection, policies_dir: Path = POLICIES_DIR
) -> None:
    chunks: dict[str, tuple[str, dict[str, str]]] = {}
    for path in sorted(policies_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        title_line = text.partition("\n")[0]
        title = title_line.removeprefix("# ").strip()
        if not title_line.startswith("# ") or not title:
            raise ValueError(f"{path.name} needs a level-one document title")
        headings_and_bodies = SECTION_HEADING.split(text)[1:]
        if not headings_and_bodies:
            raise ValueError(f"{path.name} needs at least one level-two section")

        for heading, body in zip(
            headings_and_bodies[::2], headings_and_bodies[1::2], strict=True
        ):
            section = heading.strip()
            body = body.strip()
            if not section or not body:
                raise ValueError(f"{path.name} has an empty section heading or body")
            chunk_id = f"{path.name}::{section}"
            if chunk_id in chunks:
                raise ValueError(f"{path.name} repeats the section heading {section!r}")
            chunks[chunk_id] = (
                f"{title}\n{section}\n\n{body}",
                {"document": title, "section": section, "source": path.name},
            )

    if not chunks:
        raise ValueError(f"No Markdown policies found in {policies_dir}")

    collection.upsert(
        ids=list(chunks),
        documents=[document for document, _ in chunks.values()],
        metadatas=[metadata for _, metadata in chunks.values()],
    )
    # Keep the derived collection in sync with sections renamed or removed from Markdown.
    stale_ids = set(collection.get(include=[])["ids"]) - chunks.keys()
    if stale_ids:
        collection.delete(ids=sorted(stale_ids))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Index company policy sections in ChromaDB."
    )
    parser.add_argument("--query", help="Print the closest section after indexing.")
    args = parser.parse_args()

    collection = open_policy_collection()
    ingest_policies(collection)
    print(f"Policy sections in ChromaDB: {collection.count()}")

    if args.query:
        result = collection.query(
            query_texts=[args.query], n_results=1, include=["metadatas", "documents"]
        )
        metadata = result["metadatas"][0][0]
        print(
            f"Top match: {metadata['document']} / {metadata['section']} "
            f"({metadata['source']})"
        )
        print(result["documents"][0][0].split("\n\n", 1)[1])


if __name__ == "__main__":
    main()
