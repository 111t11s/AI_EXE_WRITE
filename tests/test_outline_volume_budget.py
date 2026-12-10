from sqlalchemy import select

from api import novel_writing_api as writing
from api.novel_tables import tables
from api.novel_writing_store import save_outline
from api.writing_schemas import BeatDraft, OutlineDraft, OutlineRequest, VolumeDraft
from test_character_generation import novel  # noqa: F401 - pytest fixture
from test_outline_single_volume import artifact
from agents import writing_agents as agents


def test_resolved_volume_budget_uses_ratio_and_total():
    payload = OutlineRequest(total_word_count=1_000_000, volume_ratio="352", volume_number=2)
    budget = writing.resolved_volume_budget(payload, {}, 2)
    assert budget["budget"] == 500_000
    assert budget["chapter_target"] == 167


def test_resolved_volume_budget_falls_back_to_project_total():
    payload = OutlineRequest(volume_ratio="343", volume_number=3)
    budget = writing.resolved_volume_budget(payload, {"target_word_count": 900_000}, 3)
    assert budget["budget"] == 270_000


def test_write_outline_rejects_invalid_ratio():
    try:
        OutlineRequest(volume_ratio="3:0:3")
    except ValueError as exc:
        assert "大于 0" in str(exc)
    else:
        raise AssertionError("应拒绝 0 权重")


def test_save_outline_writes_per_volume_budget_and_project_ratio(novel):
    engine = novel["engine"]
    project_id = novel["project"]
    settings = {
        "target_word_min": 285_000,
        "target_word_max": 315_000,
        "volume_budgets": {2: (380_000, 420_000)},
        "volume_ratio": "343",
    }
    receipt = save_outline(engine, project_id, artifact(), (), 2, settings)
    with engine.connect() as connection:
        row = connection.execute(select(
            tables["novel_outline_volume"].c.target_word_min,
            tables["novel_outline_volume"].c.target_word_max,
        ).where(tables["novel_outline_volume"].c.id == receipt.volume_ids[0])).one()
        ratio = connection.scalar(select(tables["novel_project"].c.volume_ratio).where(
            tables["novel_project"].c.id == project_id))
    assert tuple(row) == (380_000, 420_000)
    assert ratio == "343"


def test_save_outline_falls_back_to_single_budget_without_map(novel):
    engine = novel["engine"]
    project_id = novel["project"]
    settings = {"target_word_min": 90_000, "target_word_max": 110_000}
    receipt = save_outline(engine, project_id, artifact(), (), 1, settings)
    with engine.connect() as connection:
        row = connection.execute(select(
            tables["novel_outline_volume"].c.target_word_min,
            tables["novel_outline_volume"].c.target_word_max,
        ).where(tables["novel_outline_volume"].c.id == receipt.volume_ids[0])).one()
    assert tuple(row) == (90_000, 110_000)


def test_outline_api_applies_ratio_budget_and_persists_project(novel, monkeypatch):
    contexts = []

    def fake_generate(role, context, profile=None):
        contexts.append(context)
        return artifact()

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 2, "total_word_count": 1_000_000, "volume_ratio": "343",
              "volume_theme": "第二卷"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    assert contexts[0]["outline_plan"]["target_word_min"] == 380_000
    assert contexts[0]["outline_plan"]["target_word_max"] == 420_000
    receipt = response.json()
    with novel["engine"].connect() as connection:
        row = connection.execute(select(
            tables["novel_outline_volume"].c.target_word_min,
            tables["novel_outline_volume"].c.target_word_max,
        ).where(tables["novel_outline_volume"].c.id == receipt["volume_ids"][0])).one()
        project = connection.execute(select(
            tables["novel_project"].c.target_word_count,
            tables["novel_project"].c.volume_ratio,
        ).where(tables["novel_project"].c.id == novel["project"])).one()
    assert tuple(row) == (380_000, 420_000)
    assert tuple(project) == (1_000_000, "343")
