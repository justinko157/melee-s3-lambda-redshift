CREATE TABLE IF NOT EXISTS melee.sets (
    id                VARCHAR(64),
    event_id          BIGINT,
    round_number      INT,
    full_round_text   VARCHAR(128),
    winner_entrant_id BIGINT,
    entrant1_id       BIGINT,
    entrant1_name     VARCHAR(512),
    entrant1_score    INT,
    entrant2_id       BIGINT,
    entrant2_name     VARCHAR(512),
    entrant2_score    INT,
    display_score     VARCHAR(256),
    completed_at      TIMESTAMP,
    loaded_at         TIMESTAMP
);
