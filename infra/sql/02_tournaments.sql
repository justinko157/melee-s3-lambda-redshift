CREATE TABLE IF NOT EXISTS melee.tournaments (
    id            BIGINT,
    name          VARCHAR(512),
    slug          VARCHAR(512),
    city          VARCHAR(256),
    country_code  VARCHAR(8),
    start_at      TIMESTAMP,
    end_at        TIMESTAMP,
    num_attendees INT,
    loaded_at     TIMESTAMP
);
