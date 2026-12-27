"""Read only active manifests; old corpora and quarantine are never fallback inputs."""

import argparse
import collections
import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path


def _normalize(value):
    if value is None:
        return ""
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", str(value)).casefold())


def grams(s):
    s = _normalize(s)
    if len(s) < 2:
        return list(s)
    return [s[i : i + 2] for i in range(len(s) - 1)]


class Index:
    def __init__(self, rows, fields=("subject", "action", "ocr_text")):
        self.rows = rows
        self.postings = collections.defaultdict(list)
        self.length = []
        for i, row in enumerate(rows):
            counts = collections.Counter()
            size = 0
            for field in fields:
                value = _normalize(row.get(field))
                # Both single-character names and longer phrases must match. A pair
                # spanning two unrelated fields is never evidence for a phrase.
                counts.update(value)
                if len(value) > 1:
                    counts.update(grams(value))
                size += len(value)
            self.length.append(size)
            for word, count in counts.items():
                self.postings[word].append((i, count))
        self.avg = sum(self.length) / max(1, len(rows)) or 1

    def scores(self, text):
        scores = [0.0] * len(self.rows)
        for word in sorted(set(grams(text))):
            matches = self.postings.get(word, [])
            idf = math.log(1 + (len(self.rows) - len(matches) + 0.5) / (len(matches) + 0.5))
            for i, freq in matches:
                scores[i] += idf * freq * 2.2 / (freq + 1.2 * (0.25 + 0.75 * self.length[i] / self.avg))
        return scores

    def search(self, text, k=3):
        scores = self.scores(text)
        hits = sorted((i for i, score in enumerate(scores) if score > 0), key=lambda i: (-scores[i], i))
        return [dict(self.rows[i], score=scores[i]) for i in hits[: max(0, k)]]


def load_manifest(path):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    index_path = Path(manifest["index_path"])
    if not index_path.is_absolute():
        index_path = Path(path).parent / index_path
    data = index_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest["index_sha256"]:
        raise ValueError("Active index hash mismatch: rebuild pointer, do not fall back to old labels")
    return Index(json.loads(data), manifest["search_fields"]), manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args()
    index, metadata = load_manifest(args.manifest)
    print(
        json.dumps(
            {
                "revision": metadata["revision"],
                "index_sha256": metadata["index_sha256"],
                "results": index.search(args.query, args.k),
                "note": "Candidate labels are hints, not current-use approval",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
