CREATE TABLE processed (event_id text PRIMARY KEY, profile text NOT NULL, seconds integer NOT NULL);
CREATE TABLE projection (profile text PRIMARY KEY, seconds bigint NOT NULL CHECK (seconds >= 0));
