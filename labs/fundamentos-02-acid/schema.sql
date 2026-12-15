CREATE TABLE accounts(id text PRIMARY KEY, balance bigint NOT NULL CHECK(balance>=0));
INSERT INTO accounts VALUES ('a',10000),('b',10000);
CREATE TABLE transfers(request_id text PRIMARY KEY, source text NOT NULL, destination text NOT NULL,
 amount bigint NOT NULL CHECK(amount>0), status text NOT NULL CHECK(status IN ('pending','applied','rejected')),
 CHECK(source<>destination));
