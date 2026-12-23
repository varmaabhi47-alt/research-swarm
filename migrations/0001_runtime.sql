-- Apply with: wrangler d1 execute research-swarm --remote --file=./migrations/0001_runtime.sql
CREATE TABLE IF NOT EXISTS swarm_missions (
  mission_id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('queued','running','waiting_approval','completed','failed','cancelled')),
  input_json TEXT NOT NULL,
  result_json TEXT,
  error TEXT,
  lease_owner TEXT,
  lease_token TEXT,
  lease_expires_at INTEGER,
  version INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_swarm_missions_queue ON swarm_missions(status, created_at);
CREATE TABLE IF NOT EXISTS swarm_mission_events (
  mission_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (mission_id, sequence),
  FOREIGN KEY (mission_id) REFERENCES swarm_missions(mission_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS swarm_approvals (
  approval_id TEXT PRIMARY KEY,
  mission_id TEXT NOT NULL,
  approval_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','expired')),
  requested_action_json TEXT NOT NULL,
  decided_by TEXT,
  decided_at INTEGER,
  consumed_at INTEGER,
  created_at INTEGER NOT NULL,
  UNIQUE (mission_id, approval_key),
  FOREIGN KEY (mission_id) REFERENCES swarm_missions(mission_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS swarm_idempotency_keys (
  idempotency_key TEXT PRIMARY KEY,
  mission_id TEXT NOT NULL,
  operation TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('started','completed','failed')),
  result_json TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  FOREIGN KEY (mission_id) REFERENCES swarm_missions(mission_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS swarm_checkpoints (
  thread_id TEXT NOT NULL,
  checkpoint_ns TEXT NOT NULL DEFAULT '',
  checkpoint_id TEXT NOT NULL,
  parent_checkpoint_id TEXT,
  type TEXT NOT NULL,
  checkpoint TEXT NOT NULL,
  metadata TEXT NOT NULL,
  PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE INDEX IF NOT EXISTS idx_swarm_checkpoints_latest
  ON swarm_checkpoints(thread_id, checkpoint_ns, checkpoint_id DESC);
CREATE TABLE IF NOT EXISTS swarm_checkpoint_writes (
  thread_id TEXT NOT NULL,
  checkpoint_ns TEXT NOT NULL DEFAULT '',
  checkpoint_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  task_path TEXT NOT NULL DEFAULT '',
  idx INTEGER NOT NULL,
  channel TEXT NOT NULL,
  type TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX IF NOT EXISTS idx_swarm_checkpoint_writes
  ON swarm_checkpoint_writes(thread_id, checkpoint_ns, checkpoint_id);
