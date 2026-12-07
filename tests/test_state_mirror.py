from tinyrooms_automata.client.state import WorldState


def test_snapshot_and_events_render_perception():
    ws = WorldState(bot_username="pip_bot")
    ws.apply_snapshot(
        {
            "id": "lobby",
            "label": "Grand Lobby",
            "description": "A cozy lobby with warm lamps.",
            "exits": [{"id": "north", "label": "Cafe", "locked": False}],
            "props": [{"instance_id": "lamp1", "label": "Brass Lamp"}],
            "occupants": [
                {"id": "u1", "username": "pip_bot"},
                {"id": "u2", "username": "alice", "title": "Explorer"},
            ],
            "npcs": [{"id": "npc_barista", "name": "Milo"}],
            "room_cards": [{"stack_id": "c1", "label": "Coffee Bean", "quantity": 2}],
            "counters": {"energy": 18, "max_energy": 20, "health": 20, "max_health": 20},
        }
    )

    ws.apply_event({"type": "chat.message", "speaker": "alice", "text": "Hey pip_bot!"})
    ws.apply_event({"type": "counter.updated", "energy": 17})

    digest = ws.render_perception_digest()
    assert "Grand Lobby" in digest
    assert "@alice (Explorer)" in digest
    assert "pip_bot" in digest
    assert "@way:north" in digest
    assert "@prop:lamp1" in digest
    assert "@card:c1" in digest
    assert "@peep:npc_barista" in digest
    assert "Energy 17/20" in digest
    assert "Hey pip_bot!" in digest
    assert "lobby" in ws.known_rooms
