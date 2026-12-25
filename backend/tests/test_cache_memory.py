"""Cache + per-user memory bounds (RAM safety on 16 GB hosts)."""

from __future__ import annotations

from vebox.cache import ResponseCache, TTLLRUCache, UserMemory, normalize_for_semantic_key


def test_ttl_lru_hit_and_expiry():
    cache: TTLLRUCache[str] = TTLLRUCache(max_entries=10, ttl_seconds=10.0)
    cache.set("a", "hello", now=0.0)
    assert cache.get("a", now=5.0) == "hello"
    assert cache.get("a", now=11.0) is None  # expired
    assert cache.hits == 1 and cache.misses == 1


def test_lru_eviction_is_bounded():
    cache: TTLLRUCache[str] = TTLLRUCache(max_entries=3, ttl_seconds=100.0)
    for i in range(5):
        cache.set(f"k{i}", str(i), now=0.0)
    assert len(cache._store) == 3
    # k0/k1 were evicted, k2..k4 remain.
    assert cache.get("k0", now=0.0) is None
    assert cache.get("k4", now=0.0) == "4"


def test_semantic_normalization_matches_paraphrase_punctuation():
    a = normalize_for_semantic_key("What time is it?")
    b = normalize_for_semantic_key("what   time is it")
    assert a == b


def test_response_cache_exact_then_semantic():
    rc = ResponseCache(max_entries=8, ttl_seconds=60.0)
    exact = ResponseCache.exact_key([{"role": "user", "content": "hi"}], "chat")
    semantic = ResponseCache.semantic_key("Hi!")
    assert rc.get(exact, semantic) is None
    rc.set(exact, semantic, "hello there")
    assert rc.get(exact, semantic) == "hello there"
    # Different exact key, same semantic → still served.
    other = ResponseCache.exact_key([{"role": "user", "content": "HI"}], "chat")
    assert rc.get(other, ResponseCache.semantic_key("hi")) == "hello there"
    stats = rc.stats()
    assert stats["exact"]["entries"] == 1


def test_response_cache_never_stores_empty():
    rc = ResponseCache(max_entries=4, ttl_seconds=10.0)
    rc.set("x", "y", "")
    assert rc.get("x", "y") is None


def test_user_memory_bounds_and_lru_eviction():
    mem = UserMemory(max_users=2, max_turns=2)
    mem.append("u1", "user", "a")
    mem.append("u2", "user", "b")
    mem.append("u1", "assistant", "a2")  # touches u1
    mem.append("u3", "user", "c")        # evicts u2 (least recently touched)
    assert mem.get("u2") == []
    assert len(mem.get("u1")) == 2
    assert len(mem.get("u3")) == 1


def test_user_memory_trims_old_turns():
    mem = UserMemory(max_users=10, max_turns=2)
    for i in range(10):
        mem.append("u1", "user", f"msg{i}")
    turns = mem.get("u1")
    assert len(turns) <= 4  # max_turns * 2 (user+assistant pairs)
    assert turns[-1]["content"] == "msg9"
    stats = mem.stats()
    assert stats["active_users"] == 1
