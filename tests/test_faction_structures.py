from agents.faction_structures import GENERAL_GUIDE, faction_structure_guide
from api.creation_plan_api import _stage_construct_faction_draft
from api.writing_schemas import CreationFactionDraft, CreationRosterFaction


def test_faction_structure_guide_matches_genre():
    assert "执法堂" in faction_structure_guide("玄幻")
    assert "执法殿" in faction_structure_guide("仙侠")
    assert "刑侦队" in faction_structure_guide("悬疑刑侦")
    assert "巨型企业" in faction_structure_guide("科幻")
    assert "集团" in faction_structure_guide("都市商战")
    assert faction_structure_guide("没有匹配的题材") == GENERAL_GUIDE


def test_faction_schemas_keep_tree_structure():
    tree = "宗门\n└─ 执法堂（弟子冲突取证/惩罚）"
    draft = CreationFactionDraft(
        name="青岚宗", goal="守住灵脉",
        history="三百年前立宗，靠灵脉崛起；如今外敌压境，宗门内部也因资源分配生出裂痕",
        structure=tree)
    roster = CreationRosterFaction(name="青岚宗", structure=tree)
    assert draft.structure == tree and roster.structure == tree


def test_new_novel_stage_keeps_faction_structure():
    tree = "总堂\n└─ 执法堂（门规/取证）"
    draft = _stage_construct_faction_draft({
        "name": "界面验证总堂", "goal": "守住城邦资源", "structure": tree,
        "base_power": "三百人", "special_limit": "远距离传输受限",
    })
    assert draft["structure"] == tree
