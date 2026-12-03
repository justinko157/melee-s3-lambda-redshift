from transform import event_row, set_row, to_ndjson, tournament_row, ts

LOADED = "2026-12-02 06:00:00"


def test_ts_converts_unix_and_none():
    assert ts(1764460800) == "2025-11-30 00:00:00"
    assert ts(None) is None


def test_tournament_row():
    node = {"id": 7, "name": "Big House", "slug": "tournament/big-house", "city": "Detroit",
            "countryCode": "US", "startAt": 1764460800, "endAt": 1764547200, "numAttendees": 1200}
    assert tournament_row(node, LOADED) == {
        "id": 7, "name": "Big House", "slug": "tournament/big-house", "city": "Detroit",
        "country_code": "US", "start_at": "2025-11-30 00:00:00", "end_at": "2025-12-01 00:00:00",
        "num_attendees": 1200, "loaded_at": LOADED}


def test_event_row():
    node = {"id": 55, "name": "Melee Singles", "numEntrants": 900, "startAt": 1764460800,
            "videogame": {"id": 1}}
    assert event_row(node, tournament_id=7, loaded_at=LOADED) == {
        "id": 55, "tournament_id": 7, "name": "Melee Singles", "num_entrants": 900,
        "start_at": "2025-11-30 00:00:00", "loaded_at": LOADED}


def test_set_row_two_entrants():
    node = {"id": 99, "round": -2, "fullRoundText": "Losers Round 1", "displayScore": "Mango 3 - Zain 2",
            "completedAt": 1764460800, "winnerId": 11,
            "slots": [{"entrant": {"id": 11, "name": "Mango"}, "standing": {"stats": {"score": {"value": 3}}}},
                      {"entrant": {"id": 12, "name": "Zain"}, "standing": {"stats": {"score": {"value": 2}}}}]}
    r = set_row(node, event_id=5, loaded_at=LOADED)
    assert r["id"] == "99" and r["event_id"] == 5 and r["round_number"] == -2
    assert r["full_round_text"] == "Losers Round 1" and r["display_score"] == "Mango 3 - Zain 2"
    assert (r["entrant1_id"], r["entrant1_name"], r["entrant1_score"]) == (11, "Mango", 3)
    assert (r["entrant2_id"], r["entrant2_name"], r["entrant2_score"]) == (12, "Zain", 2)
    assert r["winner_entrant_id"] == 11 and r["completed_at"] == "2025-11-30 00:00:00"
    assert r["loaded_at"] == LOADED


def test_set_row_bye_and_dq():
    node = {"id": 100, "round": 1, "fullRoundText": "Winners Round 1", "displayScore": "DQ",
            "completedAt": 1764460800, "winnerId": 11,
            "slots": [{"entrant": {"id": 11, "name": "Mango"}, "standing": {"stats": {"score": {"value": -1}}}},
                      {"entrant": None, "standing": None}]}
    r = set_row(node, 5, LOADED)
    assert r["entrant1_score"] == -1
    assert r["entrant2_id"] is None and r["entrant2_name"] is None and r["entrant2_score"] is None


def test_set_row_with_single_slot_list():
    node = {"id": 101, "round": 1, "fullRoundText": "W1", "displayScore": None,
            "completedAt": 1764460800, "winnerId": None,
            "slots": [{"entrant": {"id": 1, "name": "A"}, "standing": None}]}
    r = set_row(node, 5, LOADED)
    assert r["entrant2_id"] is None and r["entrant1_score"] is None


def test_empty_nodes_give_all_none_values():
    assert set(tournament_row({}, LOADED).values()) == {None, LOADED}
    assert set_row({}, 5, LOADED)["id"] is None


def test_to_ndjson_one_object_per_line():
    assert to_ndjson([{"a": 1}, {"a": None}]) == b'{"a": 1}\n{"a": null}\n'
    assert to_ndjson([{"n": "Léo"}]) == '{"n": "Léo"}\n'.encode("utf-8")
