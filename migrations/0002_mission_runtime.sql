-- Transactional mission runtime invariants. Apply after 0001_runtime.sql.
CREATE TRIGGER IF NOT EXISTS swarm_mission_created_event
AFTER INSERT ON swarm_missions
BEGIN
  INSERT INTO swarm_mission_events (mission_id, sequence, event_type, payload_json, created_at)
  VALUES (NEW.mission_id,
    COALESCE((SELECT MAX(sequence) FROM swarm_mission_events WHERE mission_id=NEW.mission_id),0)+1,
    'mission_created',
    json_object('status',NEW.status,'version',NEW.version),
    NEW.created_at);
END;

CREATE TRIGGER IF NOT EXISTS swarm_mission_updated_event
AFTER UPDATE ON swarm_missions
WHEN OLD.status IS NOT NEW.status
  OR OLD.lease_owner IS NOT NEW.lease_owner
  OR OLD.lease_expires_at IS NOT NEW.lease_expires_at
  OR OLD.result_json IS NOT NEW.result_json
  OR OLD.error IS NOT NEW.error
BEGIN
  INSERT INTO swarm_mission_events (mission_id, sequence, event_type, payload_json, created_at)
  VALUES (NEW.mission_id,
    COALESCE((SELECT MAX(sequence) FROM swarm_mission_events WHERE mission_id=NEW.mission_id),0)+1,
    'mission_updated',
    json_object('status',NEW.status,'version',NEW.version,
                'lease_owner',NEW.lease_owner,'lease_expires_at',NEW.lease_expires_at,
                'error',NEW.error),
    NEW.updated_at);
END;

CREATE TRIGGER IF NOT EXISTS swarm_approval_decision_event
AFTER UPDATE OF status ON swarm_approvals
WHEN OLD.status='pending' AND NEW.status IN ('approved','rejected','expired')
BEGIN
  INSERT INTO swarm_mission_events (mission_id, sequence, event_type, payload_json, created_at)
  VALUES (NEW.mission_id,
    COALESCE((SELECT MAX(sequence) FROM swarm_mission_events WHERE mission_id=NEW.mission_id),0)+1,
    'approval_decided',
    json_object('approval_key',NEW.approval_key,'status',NEW.status,'decided_by',NEW.decided_by),
    COALESCE(NEW.decided_at,NEW.created_at));
END;

CREATE TRIGGER IF NOT EXISTS swarm_consume_approval_on_effect
AFTER INSERT ON swarm_idempotency_keys
WHEN EXISTS (
  SELECT 1 FROM swarm_approvals
  WHERE mission_id=NEW.mission_id AND approval_key=json_extract(NEW.result_json,'$.approval_key')
)
BEGIN
  UPDATE swarm_approvals SET consumed_at=NEW.created_at
  WHERE mission_id=NEW.mission_id
    AND approval_key=json_extract(NEW.result_json,'$.approval_key')
    AND status='approved' AND consumed_at IS NULL;
END;

CREATE TRIGGER IF NOT EXISTS swarm_approval_requested
AFTER INSERT ON swarm_approvals
WHEN NEW.status='pending'
BEGIN
  UPDATE swarm_missions SET status='waiting_approval',
    lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
    version=version+1, updated_at=NEW.created_at
  WHERE mission_id=NEW.mission_id AND status IN ('queued','running');
END;

CREATE TRIGGER IF NOT EXISTS swarm_approval_resolved
AFTER UPDATE OF status ON swarm_approvals
WHEN OLD.status='pending' AND NEW.status IN ('approved','rejected','expired')
BEGIN
  UPDATE swarm_missions SET
    status=CASE WHEN NEW.status='approved' THEN 'queued' ELSE 'cancelled' END,
    version=version+1, updated_at=COALESCE(NEW.decided_at,NEW.created_at)
  WHERE mission_id=NEW.mission_id AND status='waiting_approval';
END;

