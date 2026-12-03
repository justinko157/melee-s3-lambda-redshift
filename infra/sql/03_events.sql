CREATE TABLE IF NOT EXISTS melee.events (
    id            BIGINT,
    tournament_id BIGINT,
    name          VARCHAR(512),
    num_entrants  INT,
    start_at      TIMESTAMP,
    loaded_at     TIMESTAMP
);
