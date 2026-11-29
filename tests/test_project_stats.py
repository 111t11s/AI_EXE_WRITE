from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_project_stats_counts_words_chapters_and_volume_outlines(novel):
    project = novel["project"]
    client, headers = novel["client"], novel["headers"]["writer"]
    novel["create"]("chapters", project_id=project, volume_id=novel["volume"], chapter_number=1,
                    title="第一章", summary="已有正文", content="正文内容", status="draft", word_count=4)
    novel["create"]("chapters", project_id=project, volume_id=novel["volume"], chapter_number=2,
                    title="第二章", summary="尚未写作", content="", status="planned", word_count=0)
    response = client.get(f"/api/v1/writing/projects/{project}/stats", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total_words"] == 4
    assert data["completed_chapters"] == 1
    assert data["outline_volumes"] == 1
    assert data["target_word_count"] == 0
