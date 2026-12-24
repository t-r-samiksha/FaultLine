-- Runs once, when the database is first created. Local development passwords only.
CREATE ROLE courier_job NOLOGIN;                            -- the limited account the pipeline's steps run as
CREATE ROLE faultline_reader LOGIN PASSWORD 'reader';       -- can read and nothing else
