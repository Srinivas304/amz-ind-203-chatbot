CREATE TABLE IF NOT EXISTS tickets (
  ticket_id BIGSERIAL PRIMARY KEY,
  user_email TEXT NOT NULL,
  issue TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('Authentication', 'Payment', 'Technical', 'General Inquiry', 'Other')),
  priority TEXT NOT NULL CHECK (priority IN ('Low', 'Medium', 'High')),
  summary TEXT NOT NULL,
  response TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'In Progress', 'Resolved', 'Closed')),
  assigned_team TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tickets_user_email_created_at
  ON tickets (user_email, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_tickets_status
  ON tickets (status);

CREATE INDEX IF NOT EXISTS idx_tickets_priority
  ON tickets (priority);
