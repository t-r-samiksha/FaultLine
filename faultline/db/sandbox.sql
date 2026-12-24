-- The sandbox: a disposable copy where replays run. FAULTLINE uses this limited login, not the admin.
CREATE ROLE sandbox LOGIN PASSWORD 'sandbox';
GRANT CREATE ON DATABASE sandbox TO sandbox;
