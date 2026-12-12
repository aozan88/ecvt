-- Library loans (public fixture): the tables behind openapi.json.
CREATE TABLE members (
  id TEXT PRIMARY KEY,
  name VARCHAR(80) NOT NULL
);
CREATE TABLE books (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL
);
CREATE TABLE loans (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL REFERENCES books(id),
  member_id TEXT NOT NULL REFERENCES members(id),
  status TEXT NOT NULL CHECK (status IN ('active', 'returned')),
  due_date DATE NOT NULL
);
