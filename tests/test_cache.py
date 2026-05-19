"""Tests for the cache management module."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from cookiecutter.cache import (
    CACHE_INDEX_FILENAME,
    CacheEntry,
    CacheIdentity,
    _format_size,
    _get_dir_size,
    _get_index_path,
    _load_index,
    _normalize_url,
    _resolve_identity_hashes,
    _save_index,
    add_to_cache_index,
    clean_templates,
    find_entries_by_ref,
    find_entries_by_template_name,
    find_entry_by_identity,
    get_cache_info,
    list_templates,
    refresh_template,
    update_last_used,
    update_last_used_by_identity,
    update_last_used_by_path,
)
from cookiecutter.config import DEFAULT_CONFIG
from cookiecutter.exceptions import AmbiguousCacheIdentity


@pytest.fixture
def cache_dir(tmp_path):
    """Create a temporary cache directory for testing."""
    cache_path = tmp_path / 'cache'
    cache_path.mkdir()
    return str(cache_path)


@pytest.fixture
def mock_config(mocker, cache_dir):
    """Mock the get_user_config function to return a custom config."""
    mock_config = {
        'cookiecutters_dir': cache_dir,
        'replay_dir': '/tmp/replay',
        'default_context': {},
        'abbreviations': DEFAULT_CONFIG['abbreviations'],
    }
    mocker.patch('cookiecutter.cache.get_user_config', return_value=mock_config)
    return mock_config


class TestCacheIdentity:
    """Tests for CacheIdentity dataclass."""

    def test_create_identity(self):
        """Test creating a CacheIdentity."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )
        assert identity.template_type == 'git'
        assert identity.source_url == 'https://github.com/user/repo.git'
        assert identity.original_ref == 'gh:user/repo'
        assert identity.checkout == 'main'
        assert identity.directory == 'subdir'

    def test_identity_is_immutable(self):
        """Test that CacheIdentity is frozen (immutable)."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        with pytest.raises(AttributeError):
            identity.checkout = 'main'

    def test_compute_hash_stability(self):
        """Test that the same identity always produces the same hash."""
        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
        )
        assert identity1.compute_hash() == identity2.compute_hash()

    def test_compute_hash_different_original_ref(self):
        """Test that different original_ref produces different hash."""
        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
        )
        assert identity1.compute_hash() != identity2.compute_hash()

    def test_compute_hash_different_checkouts(self):
        """Test that different checkouts produce different hashes."""
        identity_main = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
        )
        identity_develop = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='develop',
        )
        assert identity_main.compute_hash() != identity_develop.compute_hash()

    def test_compute_hash_different_directories(self):
        """Test that different directories produce different hashes."""
        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            directory='template1',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            directory='template2',
        )
        assert identity1.compute_hash() != identity2.compute_hash()

    def test_compute_hash_different_types(self):
        """Test that different template types produce different hashes."""
        identity_git = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
        )
        identity_zip = CacheIdentity(
            template_type='zip',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
        )
        assert identity_git.compute_hash() != identity_zip.compute_hash()

    def test_compute_hash_url_normalization(self):
        """Test that URL normalization is applied in hash computation."""
        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git/',
            original_ref='test',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo',
            original_ref='test',
        )
        assert identity1.compute_hash() == identity2.compute_hash()

    def test_compute_hash_length(self):
        """Test that identity hashes are 16 characters long."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='test',
        )
        assert len(identity.compute_hash()) == 16


class TestCacheIndex:
    """Tests for cache index operations."""

    def test_get_index_path(self, cache_dir):
        """Test that index path is correctly constructed."""
        index_path = _get_index_path(cache_dir)
        assert index_path == os.path.join(cache_dir, CACHE_INDEX_FILENAME)

    def test_load_index_empty(self, cache_dir):
        """Test loading index when file doesn't exist."""
        index = _load_index(cache_dir)
        assert 'version' in index
        assert 'templates' in index
        assert index['templates'] == {}
        assert index['version'] == 4

    def test_load_index_existing(self, cache_dir):
        """Test loading an existing index file."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry = CacheEntry.create(identity, cache_dir, 'test-template')
        entry_data = entry.to_dict()

        index_data = {
            'version': 4,
            'templates': {
                entry.identity_hash: entry_data,
            }
        }
        index_path = _get_index_path(cache_dir)
        with open(index_path, 'w') as f:
            json.dump(index_data, f)

        loaded = _load_index(cache_dir)
        assert loaded == index_data

    def test_load_index_invalid_json(self, cache_dir):
        """Test loading an invalid index file raises InvalidCacheIndex."""
        from cookiecutter.exceptions import InvalidCacheIndex

        index_path = _get_index_path(cache_dir)
        with open(index_path, 'w') as f:
            f.write('invalid json')

        with pytest.raises(InvalidCacheIndex):
            _load_index(cache_dir)

    def test_load_index_missing_fields(self, cache_dir):
        """Test loading index with missing required fields."""
        from cookiecutter.exceptions import InvalidCacheIndex

        index_path = _get_index_path(cache_dir)
        with open(index_path, 'w') as f:
            json.dump({'invalid': 'data'}, f)

        with pytest.raises(InvalidCacheIndex):
            _load_index(cache_dir)

    def test_save_index(self, cache_dir):
        """Test saving an index to file."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry = CacheEntry.create(identity, cache_dir, 'test-template')

        index_data = {
            'version': 4,
            'templates': {
                entry.identity_hash: entry.to_dict(),
            }
        }

        _save_index(cache_dir, index_data)

        index_path = _get_index_path(cache_dir)
        assert os.path.exists(index_path)

        with open(index_path, 'r') as f:
            loaded = json.load(f)

        assert loaded == index_data


class TestNormalizeUrl:
    """Tests for URL normalization."""

    def test_normalize_url_trailing_slash(self):
        """Test that trailing slashes are removed."""
        assert _normalize_url('https://github.com/user/repo/') == 'https://github.com/user/repo'

    def test_normalize_url_git_suffix(self):
        """Test that .git suffix is removed."""
        assert _normalize_url('https://github.com/user/repo.git') == 'https://github.com/user/repo'

    def test_normalize_url_lowercase(self):
        """Test that URLs are lowercased."""
        assert _normalize_url('HTTPS://GITHUB.COM/USER/REPO') == 'https://github.com/user/repo'

    def test_normalize_url_combined(self):
        """Test combined normalization."""
        url = 'HTTPS://GitHub.COM/User/Repo.git/'
        assert _normalize_url(url) == 'https://github.com/user/repo'


class TestCacheEntry:
    """Tests for CacheEntry dataclass."""

    def test_create_cache_entry(self, cache_dir):
        """Test creating a CacheEntry."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )

        entry = CacheEntry.create(
            identity=identity,
            cache_dir=cache_dir,
            template_name='test-template',
        )

        assert entry.identity_hash is not None
        assert len(entry.identity_hash) == 16
        assert entry.template_name == 'test-template'
        assert entry.identity == identity
        assert entry.cached_path == template_path

    def test_cache_entry_to_dict(self, cache_dir):
        """Test converting CacheEntry to dict."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://example.com/test.git',
            original_ref='test',
        )
        entry = CacheEntry.create(
            identity=identity,
            cache_dir=cache_dir,
            template_name='test',
        )

        data = entry.to_dict()
        assert isinstance(data, dict)
        assert data['template_name'] == 'test'
        assert 'identity_hash' in data
        assert 'identity' in data
        assert data['identity']['original_ref'] == 'test'

    def test_cache_entry_from_dict(self, cache_dir):
        """Test creating CacheEntry from dict."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://example.com/test.git',
            original_ref='test',
        )
        entry = CacheEntry.create(
            identity=identity,
            cache_dir=cache_dir,
            template_name='test',
        )
        data = entry.to_dict()
        restored = CacheEntry.from_dict(data)
        assert isinstance(restored, CacheEntry)
        assert restored.template_name == 'test'
        assert restored.identity_hash == entry.identity_hash
        assert restored.identity == identity


class TestAddToCacheIndex:
    """Tests for adding templates to cache index."""

    def test_add_new_template(self, cache_dir):
        """Test adding a new template to the index."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        test_file = os.path.join(template_path, 'test.txt')
        with open(test_file, 'w') as f:
            f.write('test content')

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )

        entry_id = add_to_cache_index(
            identity=identity,
            cache_dir=cache_dir,
            template_name='test-template',
        )

        assert entry_id is not None
        assert len(entry_id) == 16

        index = _load_index(cache_dir)
        assert entry_id in index['templates']

        info = index['templates'][entry_id]
        assert info['template_name'] == 'test-template'
        assert info['identity']['source_url'] == 'https://github.com/user/repo.git'
        assert info['identity']['original_ref'] == 'gh:user/repo'
        assert info['identity']['template_type'] == 'git'
        assert info['identity']['checkout'] == 'main'
        assert info['identity']['directory'] == 'subdir'
        assert 'cached_at' in info
        assert 'last_used' in info
        assert info['size_bytes'] > 0

    def test_add_same_repo_different_original_refs(self, cache_dir):
        """Test that same repo with different original refs get different identity hashes."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
        )

        id1 = add_to_cache_index(identity1, cache_dir, 'test-template')
        id2 = add_to_cache_index(identity2, cache_dir, 'test-template')

        assert id1 != id2

        index = _load_index(cache_dir)
        assert len(index['templates']) == 2

    def test_add_same_repo_different_branches(self, cache_dir):
        """Test that the same repo with different branches get different identity hashes."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity_main = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='main',
        )
        identity_develop = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='develop',
        )

        id_main = add_to_cache_index(identity_main, cache_dir, 'test-template')
        id_develop = add_to_cache_index(identity_develop, cache_dir, 'test-template')

        assert id_main != id_develop

        index = _load_index(cache_dir)
        assert len(index['templates']) == 2


class TestFindEntriesByRef:
    """Tests for finding cache entries by reference."""

    def test_find_by_identity_hash(self, cache_dir):
        """Test finding a cache entry by identity hash."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'my-template')

        entries = find_entries_by_ref(entry_id, cache_dir)
        assert len(entries) == 1
        assert entries[0].template_name == 'my-template'

    def test_find_by_template_name(self, cache_dir):
        """Test finding cache entries by template name."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        add_to_cache_index(identity, cache_dir, 'my-template')

        entries = find_entries_by_ref('my-template', cache_dir)
        assert len(entries) >= 1
        assert entries[0].template_name == 'my-template'

    def test_find_by_original_ref(self, cache_dir):
        """Test finding a cache entry by original reference."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        add_to_cache_index(identity, cache_dir, 'my-template')

        entries = find_entries_by_ref('gh:user/repo', cache_dir)
        assert len(entries) >= 1
        assert entries[0].identity.original_ref == 'gh:user/repo'

    def test_find_with_checkout_filter(self, cache_dir):
        """Test finding with checkout filtering."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity_main = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='main',
        )
        identity_develop = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='develop',
        )

        add_to_cache_index(identity_main, cache_dir, 'my-template')
        add_to_cache_index(identity_develop, cache_dir, 'my-template')

        entries_main = find_entries_by_ref('my-template', cache_dir, checkout='main')
        entries_develop = find_entries_by_ref('my-template', cache_dir, checkout='develop')

        assert len(entries_main) == 1
        assert entries_main[0].identity.checkout == 'main'
        assert len(entries_develop) == 1
        assert entries_develop[0].identity.checkout == 'develop'

    def test_find_not_found(self, cache_dir):
        """Test finding a nonexistent entry returns empty list."""
        entries = find_entries_by_ref('nonexistent', cache_dir)
        assert entries == []

    def test_find_returns_all_matches(self, cache_dir):
        """Test that find_entries_by_ref returns all matching entries."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='develop',
        )

        add_to_cache_index(identity1, cache_dir, 'my-template')
        add_to_cache_index(identity2, cache_dir, 'my-template')

        entries = find_entries_by_ref('my-template', cache_dir)
        assert len(entries) == 2


class TestFindEntryByIdentity:
    """Tests for finding cache entries by exact CacheIdentity."""

    def test_find_exact_identity(self, cache_dir):
        """Test finding a cache entry by exact CacheIdentity."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )
        add_to_cache_index(identity, cache_dir, 'my-template')

        entry = find_entry_by_identity(identity, cache_dir)
        assert entry is not None
        assert entry.identity == identity

    def test_find_identity_not_found(self, cache_dir):
        """Test finding a nonexistent identity returns None."""
        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
        )
        entry = find_entry_by_identity(identity, cache_dir)
        assert entry is None


class TestFindEntriesByTemplateName:
    """Tests for finding all entries with the same template name."""

    def test_find_multiple_versions(self, cache_dir):
        """Test finding all entries sharing the same template name."""
        template_path = os.path.join(cache_dir, 'my-template')
        os.makedirs(template_path)

        identity_main = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='main',
        )
        identity_develop = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='develop',
        )

        add_to_cache_index(identity_main, cache_dir, 'my-template')
        add_to_cache_index(identity_develop, cache_dir, 'my-template')

        entries = find_entries_by_template_name('my-template', cache_dir)
        assert len(entries) == 2
        checkouts = {e.identity.checkout for e in entries}
        assert 'main' in checkouts
        assert 'develop' in checkouts


class TestUpdateLastUsed:
    """Tests for updating last_used timestamp."""

    def test_update_last_used_existing(self, cache_dir):
        """Test updating last_used for an existing template."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        old_time = int(time.time()) - 100
        index = _load_index(cache_dir)
        index['templates'][entry_id]['last_used'] = old_time
        index['templates'][entry_id]['cached_at'] = old_time
        _save_index(cache_dir, index)

        update_last_used(cache_dir, entry_id)

        index = _load_index(cache_dir)
        assert index['templates'][entry_id]['last_used'] > old_time

    def test_update_last_used_by_identity(self, cache_dir):
        """Test updating using CacheIdentity."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        old_time = int(time.time()) - 100
        index = _load_index(cache_dir)
        index['templates'][entry_id]['last_used'] = old_time
        index['templates'][entry_id]['cached_at'] = old_time
        _save_index(cache_dir, index)

        update_last_used_by_identity(cache_dir, identity)

        index = _load_index(cache_dir)
        assert index['templates'][entry_id]['last_used'] > old_time

    def test_update_last_used_by_path_with_multiple_entries(self, cache_dir):
        """Test updating by path when multiple entries share the same path."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity_main = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
            checkout='main',
        )
        identity_develop = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
            checkout='develop',
        )

        id_main = add_to_cache_index(identity_main, cache_dir, 'test-template')
        id_develop = add_to_cache_index(identity_develop, cache_dir, 'test-template')

        old_time = int(time.time()) - 100
        index = _load_index(cache_dir)
        for eid in [id_main, id_develop]:
            index['templates'][eid]['last_used'] = old_time
            index['templates'][eid]['cached_at'] = old_time
        _save_index(cache_dir, index)

        update_last_used_by_path(cache_dir, template_path, checkout='main')

        index = _load_index(cache_dir)
        assert index['templates'][id_main]['last_used'] > old_time
        assert index['templates'][id_develop]['last_used'] == old_time


class TestListTemplates:
    """Tests for listing cached templates."""

    def test_list_empty_cache(self, mock_config, cache_dir):
        """Test listing templates when cache is empty."""
        templates = list_templates()
        assert templates == []

    def test_list_with_templates(self, mock_config, cache_dir):
        """Test listing templates when cache has templates."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )
        add_to_cache_index(identity, cache_dir, 'test-template')

        templates = list_templates()
        assert len(templates) == 1
        assert templates[0]['name'] == 'test-template'
        assert templates[0]['source_url'] == 'https://github.com/user/repo.git'
        assert templates[0]['original_ref'] == 'gh:user/repo'
        assert templates[0]['template_type'] == 'git'
        assert templates[0]['checkout'] == 'main'
        assert templates[0]['directory'] == 'subdir'
        assert templates[0]['exists'] is True

    def test_list_includes_directory_field(self, mock_config, cache_dir):
        """Test that list includes directory and directory field."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='main',
            directory='subdir',
        )
        add_to_cache_index(identity, cache_dir, 'test-template')

        templates = list_templates()
        assert len(templates) == 1
        assert templates[0]['directory'] == 'subdir'


class TestCleanTemplates:
    """Tests for cleaning cached templates."""

    def test_clean_by_identity_hashes(self, mock_config, cache_dir):
        """Test cleaning specific identity hashes."""
        for name in ['template1', 'template2']:
            template_path = os.path.join(cache_dir, name)
            os.makedirs(template_path)
            identity = CacheIdentity(
                template_type='git',
                source_url=f'https://github.com/test/{name}.git',
                original_ref=f'https://github.com/test/{name}.git',
            )
            add_to_cache_index(identity, cache_dir, name)

        index = _load_index(cache_dir)
        identity_hashes = list(index['templates'].keys())

        result = clean_templates(identity_hashes=identity_hashes)

        assert len(result['removed']) == 2

        index = _load_index(cache_dir)
        assert index['templates'] == {}

    def test_clean_requires_params(self, mock_config, cache_dir):
        """Test that clean_templates raises ValueError with no params."""
        with pytest.raises(ValueError, match="Either identity_hashes or older_than_days must be specified"):
            clean_templates()


class TestUtilityFunctions:
    """Tests for utility functions."""

    def test_format_size(self):
        """Test formatting size in bytes to human-readable string."""
        assert _format_size(0) == '0 B'
        assert _format_size(512) == '512 B'
        assert _format_size(1024) == '1.0 KB'
        assert _format_size(1024 * 1024) == '1.0 MB'
        assert _format_size(1024 * 1024 * 1024) == '1.0 GB'

    def test_get_dir_size(self, tmp_path):
        """Test calculating directory size."""
        test_dir = tmp_path / 'test'
        test_dir.mkdir()

        file1 = test_dir / 'file1.txt'
        file1.write_text('a' * 1000)

        subdir = test_dir / 'subdir'
        subdir.mkdir()
        file2 = subdir / 'file2.txt'
        file2.write_text('b' * 500)

        size = _get_dir_size(str(test_dir))
        assert size >= 1500


class TestShortIdMatching:
    """Tests for short ID prefix matching and ambiguity detection."""

    def test_resolve_full_identity_hash(self, cache_dir):
        """Test resolving a full identity hash works."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        resolved = _resolve_identity_hashes([entry_id], cache_dir)
        assert resolved == [entry_id]

    def test_resolve_short_id_prefix_unique(self, cache_dir):
        """Test resolving a short ID prefix that uniquely matches one entry."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        short_id = entry_id[:8]
        resolved = _resolve_identity_hashes([short_id], cache_dir)
        assert resolved == [entry_id]

    def test_resolve_short_id_prefix_ambiguous(self, cache_dir):
        """Test that resolving an ambiguous short ID prefix raises AmbiguousCacheIdentity."""
        for name in ['template1', 'template2']:
            template_path = os.path.join(cache_dir, name)
            os.makedirs(template_path)

        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/template1.git',
            original_ref='https://github.com/test/template1.git',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/template2.git',
            original_ref='https://github.com/test/template2.git',
        )

        id1 = add_to_cache_index(identity1, cache_dir, 'template1')
        id2 = add_to_cache_index(identity2, cache_dir, 'template2')

        common_prefix = 'a' * 16
        while True:
            if id1.startswith(common_prefix) and id2.startswith(common_prefix):
                break
            common_prefix = common_prefix[:-1]
            if not common_prefix:
                pytest.skip("Unable to create ambiguous IDs for this test run")

        with pytest.raises(AmbiguousCacheIdentity) as exc_info:
            _resolve_identity_hashes([common_prefix], cache_dir)

        assert common_prefix in str(exc_info.value)
        assert 'matches 2 entries' in str(exc_info.value)
        assert id1 in str(exc_info.value)
        assert id2 in str(exc_info.value)

    def test_resolve_short_id_not_found(self, cache_dir):
        """Test that resolving a non-existent ID raises ValueError."""
        with pytest.raises(ValueError, match="No cache entry found matching"):
            _resolve_identity_hashes(['nonexistent123456'], cache_dir)

    def test_clean_with_short_id(self, mock_config, cache_dir):
        """Test cleaning using a short ID prefix."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/test.git',
            original_ref='https://github.com/test/test.git',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        short_id = entry_id[:4]
        result = clean_templates(identity_hashes=[short_id])

        assert len(result['removed']) == 1

        index = _load_index(cache_dir)
        assert index['templates'] == {}

    def test_clean_with_ambiguous_short_id(self, mock_config, cache_dir):
        """Test that cleaning with ambiguous short ID raises AmbiguousCacheIdentity."""
        for name in ['template1', 'template2']:
            template_path = os.path.join(cache_dir, name)
            os.makedirs(template_path)

        identity1 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/template1.git',
            original_ref='https://github.com/test/template1.git',
        )
        identity2 = CacheIdentity(
            template_type='git',
            source_url='https://github.com/test/template2.git',
            original_ref='https://github.com/test/template2.git',
        )

        id1 = add_to_cache_index(identity1, cache_dir, 'template1')
        id2 = add_to_cache_index(identity2, cache_dir, 'template2')

        common_prefix = 'a' * 16
        while True:
            if id1.startswith(common_prefix) and id2.startswith(common_prefix):
                break
            common_prefix = common_prefix[:-1]
            if not common_prefix:
                pytest.skip("Unable to create ambiguous IDs for this test run")

        with pytest.raises(AmbiguousCacheIdentity):
            clean_templates(identity_hashes=[common_prefix])


class TestRefreshPreservesIdentity:
    """Tests that refresh preserves original CacheIdentity."""

    def test_refresh_uses_original_identity_ref(self, mock_config, cache_dir, mocker):
        """Test that refresh uses the original_ref from the cached entry."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='gh:user/repo',
            checkout='main',
            directory='subdir',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        mock_determine_repo_dir = mocker.patch('cookiecutter.repository.determine_repo_dir')
        mock_determine_repo_dir.return_value = (template_path, True)

        refresh_template(
            template_ref=entry_id,
            config_file=None,
            default_config=True,
        )

        call_kwargs = mock_determine_repo_dir.call_args.kwargs
        assert call_kwargs['template'] == 'gh:user/repo'
        assert call_kwargs['checkout'] == 'main'
        assert call_kwargs['directory'] == 'subdir'

    def test_refresh_override_checkout(self, mock_config, cache_dir, mocker):
        """Test that checkout parameter overrides the cached value."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            checkout='main',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        mock_determine_repo_dir = mocker.patch('cookiecutter.repository.determine_repo_dir')
        mock_determine_repo_dir.return_value = (template_path, True)

        refresh_template(
            template_ref=entry_id,
            config_file=None,
            default_config=True,
            checkout='develop',
        )

        call_kwargs = mock_determine_repo_dir.call_args.kwargs
        assert call_kwargs['checkout'] == 'develop'

    def test_refresh_override_directory(self, mock_config, cache_dir, mocker):
        """Test that directory parameter overrides the cached value."""
        template_path = os.path.join(cache_dir, 'test-template')
        os.makedirs(template_path)

        identity = CacheIdentity(
            template_type='git',
            source_url='https://github.com/user/repo.git',
            original_ref='https://github.com/user/repo.git',
            directory='subdir',
        )
        entry_id = add_to_cache_index(identity, cache_dir, 'test-template')

        mock_determine_repo_dir = mocker.patch('cookiecutter.repository.determine_repo_dir')
        mock_determine_repo_dir.return_value = (template_path, True)

        refresh_template(
            template_ref=entry_id,
            config_file=None,
            default_config=True,
            directory='otherdir',
        )

        call_kwargs = mock_determine_repo_dir.call_args.kwargs
        assert call_kwargs['directory'] == 'otherdir'
