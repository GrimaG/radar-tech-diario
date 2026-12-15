CREATE TABLE endpoints(id bigint PRIMARY KEY,evidence text NOT NULL);
INSERT INTO endpoints SELECT i, CASE WHEN i%7=0 THEN 'FAIL' WHEN i%11=0 THEN 'UNKNOWN' ELSE 'PASS' END FROM generate_series(1,100000) i;
CREATE TABLE findings(run_id text NOT NULL,endpoint_id bigint NOT NULL,status text NOT NULL CHECK(status IN ('PASS','FAIL','UNKNOWN')),PRIMARY KEY(run_id,endpoint_id));
