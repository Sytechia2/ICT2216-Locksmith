"""Unit tests for app.utils.identifiers.is_uuid."""
from app.utils.identifiers import is_uuid


class TestIsUuid:
    def test_valid_uuid4_string(self):
        assert is_uuid("550e8400-e29b-41d4-a716-446655440000") is True

    def test_valid_uuid_no_hyphens_raises_false(self):
        # Standard UUID format requires hyphens
        assert is_uuid("550e8400e29b41d4a716446655440000") is False

    def test_valid_uuid_uppercase(self):
        assert is_uuid("550E8400-E29B-41D4-A716-446655440000") is True

    def test_valid_uuid_mixed_case(self):
        assert is_uuid("550e8400-E29B-41d4-A716-446655440000") is True

    def test_empty_string_returns_false(self):
        assert is_uuid("") is False

    def test_none_returns_false(self):
        assert is_uuid(None) is False

    def test_integer_returns_false(self):
        assert is_uuid(12345) is False

    def test_arbitrary_string_returns_false(self):
        assert is_uuid("not-a-uuid") is False

    def test_too_short_string_returns_false(self):
        assert is_uuid("550e8400-e29b-41d4-a716") is False

    def test_too_long_string_returns_false(self):
        assert is_uuid("550e8400-e29b-41d4-a716-446655440000-extra") is False

    def test_uuid_with_braces_returns_false(self):
        # Python UUID() does not accept braces
        assert is_uuid("{550e8400-e29b-41d4-a716-446655440000}") is False

    def test_all_zeros_is_valid_uuid(self):
        assert is_uuid("00000000-0000-0000-0000-000000000000") is True

    def test_all_fs_is_valid_uuid(self):
        assert is_uuid("ffffffff-ffff-ffff-ffff-ffffffffffff") is True

    def test_invalid_chars_returns_false(self):
        assert is_uuid("gggggggg-gggg-gggg-gggg-gggggggggggg") is False

    def test_list_returns_false(self):
        assert is_uuid(["550e8400-e29b-41d4-a716-446655440000"]) is False

    def test_returns_true_for_uuid_generated_at_runtime(self):
        import uuid
        assert is_uuid(str(uuid.uuid4())) is True