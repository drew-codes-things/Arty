BEGIN TRANSACTION;
CREATE TABLE allow_cards (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  kind TEXT NOT NULL,
  turn TEXT NOT NULL DEFAULT '',
  task_id INTEGER,
  text TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  answered_by TEXT NOT NULL DEFAULT '',
  answer_key TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  closed REAL,
  expires REAL NOT NULL,
  version INTEGER NOT NULL
);
INSERT INTO "allow_cards" VALUES('a6ad297bdcbd6112','owner','task','',4,'approved in time','allowed','Arty''s own key','',0.0,1.79796854157381558e+09,1.80056054156506752e+09,2);
INSERT INTO "allow_cards" VALUES('9d2882b633472b4a','owner','task','',5,'approved too long ago','allowed','Arty''s own key','',0.0,1.79796854162285971e+09,1.80056054161197662e+09,4);
INSERT INTO "allow_cards" VALUES('a03c3d3d4ead9aeb','owner','task','',6,'being carried out','allowed','Arty''s own key','',0.0,1.79796854168222641e+09,1.8005605416740756e+09,6);
INSERT INTO "allow_cards" VALUES('7222ef22fae22ced','owner','task','',7,'waits for a yes','pending','','',0.0,NULL,1.80056054172762823e+09,7);
CREATE TABLE announcements (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  task_id INTEGER,
  actions TEXT,
  created REAL NOT NULL,
  category TEXT NOT NULL DEFAULT 'other'
);
INSERT INTO "announcements" VALUES(1,'answered','Allow card answered','Allowed by Arty''s own key: approved in time',4,NULL,1.79796854158274436e+09,'approvals');
INSERT INTO "announcements" VALUES(2,'answered','Allow card answered','Allowed by Arty''s own key: approved too long ago',5,NULL,1.79796854163475966e+09,'approvals');
INSERT INTO "announcements" VALUES(3,'answered','Allow card answered','Allowed by Arty''s own key: being carried out',6,NULL,1.79796854169084763e+09,'approvals');
CREATE TABLE approved_devices (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  address TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  created REAL NOT NULL,
  last_used REAL,
  revoked REAL
, remote_control INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT '');
CREATE TABLE cards (
  id INTEGER PRIMARY KEY, topic TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL,
  box INTEGER NOT NULL DEFAULT 1, due REAL NOT NULL, right INTEGER NOT NULL DEFAULT 0, wrong INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL
);
CREATE TABLE deadlines (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, due REAL NOT NULL, notes TEXT NOT NULL DEFAULT '',
  done INTEGER NOT NULL DEFAULT 0, reminded TEXT NOT NULL DEFAULT '', created REAL NOT NULL
);
CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  starts REAL NOT NULL,
  ends REAL NOT NULL,
  all_day INTEGER NOT NULL DEFAULT 0,
  repeat TEXT,
  location TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL
);
CREATE TABLE later (
  id INTEGER PRIMARY KEY, message TEXT NOT NULL, context TEXT NOT NULL DEFAULT '[]', client TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', tools TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL,
  finished REAL
, asked REAL, confidence INTEGER, chat TEXT NOT NULL DEFAULT '', shared INTEGER NOT NULL DEFAULT 0);
INSERT INTO "later" VALUES(1,'why is the sky blue at noon','[]','','waiting','','[]',1.79796854175895643e+09,NULL,NULL,NULL,'',0);
INSERT INTO "later" VALUES(2,'who built the first lighthouse','[]','','answering','','[]',1.79796854177099442e+09,NULL,NULL,NULL,'',0);
CREATE TABLE lectures (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL, file_id TEXT, duration REAL,
    transcript TEXT, notes TEXT, cards INTEGER DEFAULT 0, error TEXT, created REAL, updated REAL
);
INSERT INTO "lectures" VALUES(1,'Networks','writing notes','',NULL,'[00:00] TCP opens with a handshake.',NULL,0,NULL,0.0,0.0);
CREATE TABLE list_items (
  id INTEGER PRIMARY KEY, list TEXT NOT NULL, item TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE notes (
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE ratings (
  id INTEGER PRIMARY KEY, turn_key TEXT NOT NULL UNIQUE, turn_time TEXT NOT NULL, user TEXT NOT NULL, assistant TEXT NOT NULL,
  tools TEXT NOT NULL DEFAULT '[]', model TEXT NOT NULL DEFAULT '', rating TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  client TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
);
CREATE TABLE schedules (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  cron TEXT,
  description TEXT NOT NULL,
  next_run REAL,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run REAL,
  last_task_id INTEGER,
  created REAL NOT NULL
, message TEXT, attempts INTEGER NOT NULL DEFAULT 0, job TEXT, shown_title TEXT NOT NULL DEFAULT '');
CREATE TABLE tasks (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  source TEXT NOT NULL DEFAULT 'api',
  schedule_id INTEGER,
  token TEXT NOT NULL,
  history TEXT,
  waiting TEXT,
  result TEXT,
  tools_used TEXT,
  snapshot_taken INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL,
  updated REAL NOT NULL
, shown_title TEXT NOT NULL DEFAULT '');
INSERT INTO "tasks" VALUES(1,'nightly report','nightly report','queued','schedule',NULL,'token-1',NULL,NULL,NULL,NULL,0,1.0,1.0,'');
INSERT INTO "tasks" VALUES(2,'half done','half done','running','chat',NULL,'token-2',NULL,NULL,NULL,NULL,0,2.0,2.0,'');
INSERT INTO "tasks" VALUES(3,'compare tide tables','compare tide tables','queued','chat',NULL,'token-3',NULL,NULL,NULL,NULL,0,3.0,3.0,'');
INSERT INTO "tasks" VALUES(4,'approved in time','approved in time','queued','chat',NULL,'token-4','{"messages": [{"role": "user", "content": "Background task #4: approved in time\n\napproved in time"}]}','{"kind": "approval", "message": "approved in time", "call": {"name": "notify_user", "arguments": {"title": "approved in time", "message": "approved in time"}}, "card": "a6ad297bdcbd6112", "decision": "approve", "note": ""}',NULL,NULL,0,4.0,4.0,'');
INSERT INTO "tasks" VALUES(5,'approved too long ago','approved too long ago','queued','chat',NULL,'token-5','{"messages": [{"role": "user", "content": "Background task #5: approved too long ago\n\napproved too long ago"}]}','{"kind": "approval", "message": "approved too long ago", "call": {"name": "notify_user", "arguments": {"title": "approved too long ago", "message": "approved too long ago"}}, "card": "9d2882b633472b4a", "decision": "approve", "note": ""}',NULL,NULL,0,5.0,5.0,'');
INSERT INTO "tasks" VALUES(6,'being carried out','being carried out','running','chat',NULL,'token-6','{"messages": [{"role": "user", "content": "Background task #6: being carried out\n\nbeing carried out"}]}','{"kind": "approval", "message": "being carried out", "call": {"name": "notify_user", "arguments": {"title": "being carried out", "message": "being carried out"}}, "card": "a03c3d3d4ead9aeb", "decision": "approve", "note": "", "applying": true}',NULL,NULL,0,6.0,6.0,'');
INSERT INTO "tasks" VALUES(7,'waits for a yes','waits for a yes','waiting','chat',NULL,'token-7','{"messages": []}','{"kind": "approval", "message": "waits for a yes", "call": {"name": "notify_user", "arguments": {"title": "never", "message": "never"}}, "card": "7222ef22fae22ced"}',NULL,NULL,0,7.0,7.0,'');
INSERT INTO "tasks" VALUES(8,'finished before','finished before','done','chat',NULL,'token-8',NULL,NULL,'All of it.',NULL,0,8.0,8.0,'');
CREATE INDEX tasks_status ON tasks(status);
CREATE INDEX tasks_finished ON tasks(status, updated);
CREATE INDEX allow_cards_version ON allow_cards(version);
CREATE INDEX allow_cards_task ON allow_cards(task_id);
COMMIT;
