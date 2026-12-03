from app.modules.agent.application import service


def test_receipt_does_not_repeat_card_titles_or_confirmation(monkeypatch):
    monkeypatch.setattr(
        service.action_repo,
        "pending",
        lambda *args: [{"proposed_tools": [{"tool": "desktop_assign"}]}],
    )
    text = service._proposal_receipt(None, None, None, "重复完整需求和操作说明")
    assert "继续聊天" in text
    assert "确认" not in text
    assert "重复完整需求" not in text


def test_reply_without_cards_preserves_the_actual_answer(monkeypatch):
    monkeypatch.setattr(service.action_repo, "pending", lambda *args: [])
    assert service._proposal_receipt(None, None, None, "原始回答") == "原始回答"
