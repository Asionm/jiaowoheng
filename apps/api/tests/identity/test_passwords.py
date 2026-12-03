from app.modules.identity.infrastructure.security import hash_password, verify_password


def test_password_is_salted_and_only_correct_password_verifies():
    first = hash_password("jiaowoheng")
    second = hash_password("jiaowoheng")
    assert first != second
    assert "jiaowoheng" not in first
    assert verify_password("jiaowoheng", first)
    assert not verify_password("wrong-password", first)
    assert not verify_password("anything", "malformed")
