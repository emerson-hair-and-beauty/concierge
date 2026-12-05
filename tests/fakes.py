"""A fake Supabase for the tests of a whole turn: tests/turn/test_fixed_plan.py and tests/loop/.

It keeps the rows, so a later turn reads what an earlier turn wrote, and it
records every write. Nothing reaches a real database.
"""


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
