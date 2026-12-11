CREATE TABLE submissions (
    submission_id TEXT PRIMARY KEY,
    received_at TEXT NOT NULL,
    uploader TEXT,
    name TEXT,
    division TEXT,
    job_card TEXT,
    rating INTEGER,
    comments TEXT,
    suggestions TEXT,
    size INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('uploading', 'pending', 'imported'))
);

CREATE INDEX submissions_inbox ON submissions (state, received_at);
CREATE INDEX submissions_rate ON submissions (uploader, received_at);

CREATE TABLE chunks (
    submission_id TEXT NOT NULL REFERENCES submissions(submission_id) ON DELETE CASCADE,
    part INTEGER NOT NULL,
    encoded TEXT NOT NULL,
    PRIMARY KEY (submission_id, part)
);
