"""Fakes for the tests of a whole turn: tests/turn/test_fixed_plan.py, tests/loop/ and the search tests.

- FakeDatabase stands in for Supabase. It keeps the rows, so a later turn reads
  what an earlier turn wrote, and it records every write.
- FakeCatalogue stands in for the product index, with its metadata filters.

Nothing reaches a real database or index.
"""
import copy


class FakeDatabase:
    """Stands in for Supabase. Keeps the rows, so a later turn reads what an earlier turn wrote."""

    def __init__(self, session_id: str, seeded: dict):
        self.rows = {table: [dict(row, session_id=session_id) for row in rows] for table, rows in seeded.items()}
        self.writes = []

    def table(self, name):
        return _FakeQuery(self, name)


class _FakeQuery:
    def __init__(self, db, name):
        self.db, self.name, self.filters, self.rows, self.changes = db, name, [], None, None

    def select(self, *columns, **kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, lambda v, wanted=value: v == wanted))
        return self

    def in_(self, column, values):
        self.filters.append((column, lambda v, wanted=set(values): v in wanted))
        return self

    def order(self, column, **kwargs):
        return self

    def limit(self, count):
        return self

    def insert(self, rows, **kwargs):
        self.rows = rows if isinstance(rows, list) else [rows]
        return self

    def upsert(self, rows, **kwargs):
        return self.insert(rows, **kwargs)

    def update(self, changes, **kwargs):
        self.changes = changes
        return self

    def _matching(self):
        return [r for r in self.db.rows.get(self.name, []) if all(test(r.get(c)) for c, test in self.filters)]

    def execute(self):
        if self.rows is not None:
            saved = []
            for row in self.rows:
                self.db.writes.append([self.name, {k: v for k, v in row.items() if not k.endswith("_at")}])
                # The database gives each row an id. A counter keeps the test the same on each run.
                saved.append({"id": f"row-{len(self.db.writes)}", **row})
                self.db.rows.setdefault(self.name, []).append(saved[-1])
            return _Response(saved)
        if self.changes is not None:
            for row in self._matching():
                row.update(self.changes)
                self.db.writes.append([self.name, {"updated": row["id"], **self.changes}])
            return _Response([])
        return _Response(self._matching())


class _Response:
    def __init__(self, data):
        self.data = data


def matches_filter(metadata: dict, condition) -> bool:
    """True when product metadata passes a Pinecone metadata filter ($and, $or, $eq, $in)."""
    for key, value in (condition or {}).items():
        if key == "$and":
            passed = all(matches_filter(metadata, part) for part in value)
        elif key == "$or":
            passed = any(matches_filter(metadata, part) for part in value)
        elif isinstance(value, dict):
            passed = all((op == "$eq" and metadata.get(key) == arg) or (op == "$in" and metadata.get(key) in arg)
                         for op, arg in value.items())
        else:
            passed = metadata.get(key) == value
        if not passed:
            return False
    return True


class FakeCatalogue:
    """Stands in for the product index. It applies the filter of each search, and records the search."""

    def __init__(self, products: list):
        self.products, self.searches = products, []

    async def query(self, query_text, top_k=5, filter=None):
        self.searches.append({"query": query_text, "top_k": top_k, "filter": filter})
        found = [copy.deepcopy(p) for p in self.products if matches_filter(p.get("metadata") or {}, filter)]
        return {"products": found[:top_k]}
