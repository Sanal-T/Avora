CREATE TABLE feedback_photos (
  id TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL,
  encoded TEXT NOT NULL
);
CREATE INDEX feedback_photos_expiry ON feedback_photos(expires_at);
