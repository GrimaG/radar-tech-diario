SET 'execution.attached' = 'false';
SET 'parallelism.default' = '2';
SET 'execution.checkpointing.interval' = '5s';
SET 'execution.checkpointing.mode' = 'EXACTLY_ONCE';
CREATE TABLE playback (profile STRING, seconds BIGINT) WITH (
 'connector'='kafka','topic'='playback.v1',
 'properties.bootstrap.servers'='kafka:9092','properties.group.id'='playback-flink-v1',
 'scan.startup.mode'='earliest-offset','format'='json'
);
CREATE TABLE totals (profile STRING,total_seconds BIGINT,PRIMARY KEY(profile) NOT ENFORCED) WITH (
 'connector'='upsert-kafka','topic'='totals.v1',
 'properties.bootstrap.servers'='kafka:9092','key.format'='json','value.format'='json',
 'sink.delivery-guarantee'='exactly-once','sink.transactional-id-prefix'='playback-totals-v1',
 'properties.transaction.timeout.ms'='120000'
);
INSERT INTO totals SELECT profile,SUM(seconds) FROM playback GROUP BY profile;
