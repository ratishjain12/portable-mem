"""Behaviour every AccountStore adapter must have (the same classes as the
memory stores, so it runs against conftest.STORES)."""

from models import LOCAL_USER


def test_local_user_exists(store):
    assert store.get_user(LOCAL_USER).id == LOCAL_USER
    assert store.get_user("nobody") is None


def test_identity_creates_user_once(store):
    assert store.find_identity("https://idp", "sub-1") is None
    first = store.user_for_identity("https://idp", "sub-1", "a@example.com", "A")
    again = store.user_for_identity("https://idp", "sub-1", "changed@example.com", "A")
    other_issuer = store.user_for_identity("https://other-idp", "sub-1", "a@example.com", "A")

    assert first.id == again.id == store.find_identity("https://idp", "sub-1").id
    assert first.email == "a@example.com"
    # Same email at another provider is a different account: never linked.
    assert other_issuer.id != first.id


def test_api_token_lifecycle(store):
    user = store.create_user("a@example.com")
    secret, record = store.create_api_token(user.id, "laptop", "cursor")

    assert secret.startswith("pm_") and record.prefix == secret[:10]
    assert (record.agent, record.read_only, record.last_used_at) == ("cursor", False, None)

    verified = store.verify_api_token(secret)
    assert verified.id == record.id and verified.user_id == user.id and verified.last_used_at
    assert store.verify_api_token(secret + "x") is None
    assert [t.id for t in store.list_api_tokens(user.id)] == [record.id]

    assert not store.revoke_api_token(record.id, "someone-else")
    assert store.revoke_api_token(record.id, user.id)
    assert store.verify_api_token(secret) is None
    assert store.list_api_tokens(user.id) == []


def test_read_only_token(store):
    _, record = store.create_api_token(LOCAL_USER, "bot", "grok-bot", read_only=True)
    assert record.read_only


def test_web_sessions(store):
    session = store.create_web_session(LOCAL_USER, ttl_seconds=60)
    expired = store.create_web_session(LOCAL_USER, ttl_seconds=-1)

    assert store.web_session_user(session) == LOCAL_USER
    assert store.web_session_user(expired) is None
    assert store.web_session_user("forged") is None
    store.delete_web_session(session)
    assert store.web_session_user(session) is None
