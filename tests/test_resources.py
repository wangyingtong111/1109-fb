# -*- coding: utf-8 -*-
#
# Copyright (C) 2012-2026 Vinay Sajip.
# Licensed to the Python Software Foundation under a contributor agreement.
# See LICENSE.txt and CONTRIBUTORS.txt.
#
from __future__ import unicode_literals

from operator import attrgetter
import io
import os
import shutil
import sys
import tempfile
import zipfile

from compat import unittest
from support import DistlibTestCase, in_github_workflow

from distlib import DistlibException
from distlib.resources import finder, finder_for_path, Resource, ResourceCache, ResourceFinder
from distlib.util import get_cache_base

HERE = os.path.abspath(os.path.dirname(__file__))
IN_GITHUB_WORKFLOW = in_github_workflow()


class InMemoryFinder(ResourceFinder):
    """
    An in-memory stand-in for an archive-backed finder.

    ``versions`` maps a member name to a list of byte contents, one per
    published archive revision. Updating the artifact simply moves the current
    revision on, so the same logical member name can resolve to different
    bytes over time. The finder records every open so tests can assert that a
    reader given a cached file path never has to touch the archive again, and
    can be told to fail a specific member's extraction to simulate an error
    midway through.
    """

    # Keep this short and relative: ResourceCache.prefix_to_dir runs the
    # prefix through os.path.abspath, so an absolute value would make the
    # on-disk layout exceed Windows path limits.
    prefix = 'imem'

    def __init__(self, versions, failing=()):
        # Bypass the file-system based ResourceFinder initialisation; there is
        # no real module or package behind this finder.
        self.module = None
        self.base = self.prefix
        self.versions = dict(versions)
        self.revision = 0
        self.failing = set(failing)
        self.opened = []
        self.calls = []

    def update(self):
        self.revision += 1

    def get_cache_info(self, resource):
        return self.prefix, resource.path

    def find(self, resource_name):
        if resource_name not in self.versions:
            return None
        resource = Resource(self, resource_name)
        resource.path = resource_name
        return resource

    def get_bytes(self, resource):
        self.calls.append(('get_bytes', resource.name))
        if resource.name in self.failing:
            raise IOError('simulated extraction failure for %r' % resource.name)
        return self.versions[resource.name][self.revision]

    def get_stream(self, resource):
        self.opened.append(resource.name)
        return io.BytesIO(self.get_bytes(resource))


class SnapshotCacheTestCase(DistlibTestCase):
    """
    Covers snapshot isolation, cache reuse, atomicity and reclamation of
    extracted resources using an in-memory finder and a normal on-disk cache.
    """

    def setUp(self):
        super(SnapshotCacheTestCase, self).setUp()
        # A unique, writable cache directory per test. os.makedirs is used
        # rather than tempfile.mkdtemp because the sandboxed environment
        # restricts files created inside mkdtemp-style directories.
        self.counter = getattr(SnapshotCacheTestCase, '_counter', 0) + 1
        SnapshotCacheTestCase._counter = self.counter
        # Use a short root near the repository: the default cache base is a
        # long sandbox path which, combined with archive-encoded prefix names,
        # can exceed Windows MAX_PATH.
        self.cache_base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            '.snapshot-cache-%d-%d' % (os.getpid(), self.counter))
        os.makedirs(self.cache_base)
        self.addCleanup(shutil.rmtree, self.cache_base, True)
        self.cache = ResourceCache(self.cache_base)
        # Count actual materialisations on disk so reuse can be distinguished
        # from merely reading bytes through the finder.
        self.extractions = []
        original_atomic_write = self.cache._atomic_write

        def counting_atomic_write(target, data):
            self.extractions.append(target)
            return original_atomic_write(target, data)

        self.cache._atomic_write = counting_atomic_write
        import distlib.resources as resources_module
        self._original_cache = resources_module.cache
        resources_module.cache = self.cache
        self.addCleanup(self._restore_module_cache, resources_module)

    def _restore_module_cache(self, resources_module):
        resources_module.cache = self._original_cache

    def _make_finder(self):
        # Member names are unique to this suite so they cannot collide with
        # protected fixture paths in the sandboxed environment.
        versions = {
            'snapshot_member.bin': [b'alpha bytes', b'beta bytes'],
            'other_member.bin': [b'first', b'second'],
        }
        return InMemoryFinder(versions)

    def test_snapshot_isolation_and_reuse(self):
        finder = self._make_finder()

        # Task A extracts revision 0 and holds onto the returned path.
        resource_a = finder.find('snapshot_member.bin')
        path_a = resource_a.file_path
        self.assertEqual(open(path_a, 'rb').read(), b'alpha bytes')

        # The artifact is updated in place; a new task extracts revision 1.
        finder.update()
        resource_b = finder.find('snapshot_member.bin')
        path_b = resource_b.file_path

        # Different content must resolve to distinct, stable paths.
        self.assertNotEqual(path_a, path_b)
        self.assertEqual(open(path_b, 'rb').read(), b'beta bytes')
        # The earlier reference still represents the bytes it originally got.
        self.assertEqual(open(path_a, 'rb').read(), b'alpha bytes')

        # Re-fetching the current revision reuses the existing entry rather
        # than extracting again: identical bytes and an identical path.
        resource_b_again = finder.find('snapshot_member.bin')
        self.assertEqual(resource_b_again.file_path, path_b)
        self.assertEqual(open(resource_b_again.file_path, 'rb').read(), b'beta bytes')
        # Two distinct contents were materialised on disk; re-fetching the
        # current revision reused its entry instead of extracting again.
        self.assertEqual(len(self.extractions), 2)
        self.assertTrue(all(os.path.exists(target) for target in self.extractions))

        # Repeated access through the same resource keeps its own snapshot.
        self.assertEqual(resource_a.file_path, path_a)
        self.assertEqual(resource_b.file_path, path_b)

    def test_cached_reader_never_reopens_archive(self):
        finder = self._make_finder()
        resource = finder.find('other_member.bin')
        path = resource.file_path
        finder.opened[:] = []
        finder.calls[:] = []

        # Reading from the returned path uses the plain file in the cache and
        # must not go back through the finder or any open archive object.
        with open(path, 'rb') as stream:
            self.assertEqual(stream.read(), b'first')
        self.assertEqual(finder.opened, [])
        self.assertEqual(finder.calls, [])

    def test_failed_extraction_leaves_no_half_finished_entry(self):
        finder = self._make_finder()
        good_a = finder.find('other_member.bin')
        good_b = finder.find('snapshot_member.bin')
        path_good_a = good_a.file_path
        path_good_b = good_b.file_path
        self.assertEqual(self.cache.entry_count(), 2)

        # A brand-new member whose extraction blows up midway must not create
        # a usable entry, register a reference or disturb existing snapshots.
        finder.versions['broken_member.bin'] = [b'never written']
        finder.failing.add('broken_member.bin')
        broken = finder.find('broken_member.bin')
        self.assertRaises(IOError, lambda: broken.file_path)

        self.assertEqual(self.cache.entry_count(), 2)
        self.assertEqual(self.cache.active_count(broken), 0)
        self.assertEqual(open(path_good_a, 'rb').read(), b'first')
        self.assertEqual(open(path_good_b, 'rb').read(), b'alpha bytes')
        # No temporary extraction artefact is left behind.
        leftovers = []
        for root, dirs, files in os.walk(self.cache_base):
            leftovers.extend(name for name in files if name.endswith('.tmp'))
        self.assertEqual(leftovers, [])

    def test_reclamation_tracking_with_multiple_users(self):
        finder = self._make_finder()
        first = finder.find('other_member.bin')
        second = finder.find('other_member.bin')
        first_path = first.file_path
        second_path = second.file_path

        # Same bytes from two users share one cached entry and path.
        self.assertEqual(first_path, second_path)
        self.assertEqual(self.cache.entry_count(), 1)
        self.assertEqual(self.cache.active_count(first), 2)
        self.assertTrue(os.path.exists(first_path))

        # The first user going away must not reclaim the still-used entry.
        self.assertFalse(first.release())
        self.assertTrue(os.path.exists(first_path))
        self.assertEqual(self.cache.entry_count(), 1)
        self.assertEqual(open(second_path, 'rb').read(), b'first')

        # The last release is precisely when the storage can be reclaimed.
        self.assertTrue(second.release())
        self.assertFalse(os.path.exists(os.path.dirname(first_path)))
        self.assertEqual(self.cache.entry_count(), 0)

        # Releasing again, or releasing a resource that never cached a path,
        # is a harmless no-op.
        self.assertFalse(second.release())
        untouched = finder.find('snapshot_member.bin')
        self.assertFalse(untouched.release())

    def test_distinct_versions_reclaim_independently(self):
        finder = self._make_finder()
        old = finder.find('snapshot_member.bin')
        old_path = old.file_path
        finder.update()
        new = finder.find('snapshot_member.bin')
        new_path = new.file_path
        self.assertEqual(self.cache.entry_count(), 2)

        self.assertTrue(old.release())
        self.assertFalse(os.path.exists(os.path.dirname(old_path)))
        # The newer snapshot is unaffected by reclaiming the older one.
        self.assertTrue(os.path.exists(new_path))
        self.assertEqual(open(new_path, 'rb').read(), b'beta bytes')
        self.assertTrue(new.release())
        self.assertEqual(self.cache.entry_count(), 0)

    def test_plain_file_resource_still_served_directly(self):
        finder = self._make_finder()
        # A finder which reports no cache prefix means the resource is already
        # a normal file on disk and the cache must pass the path straight
        # through without reference counting.
        original_info = finder.get_cache_info
        finder.get_cache_info = lambda resource: (None, resource.path)
        resource = finder.find('other_member.bin')
        self.assertEqual(resource.file_path, 'other_member.bin')
        self.assertEqual(self.cache.entry_count(), 0)
        self.assertFalse(resource.release())
        finder.get_cache_info = original_info

    def test_concurrent_users_share_entry_and_reclaim_safely(self):
        import threading
        finder = self._make_finder()
        user_count = 12
        barrier = threading.Barrier(user_count)
        results = []
        errors = []

        def worker():
            try:
                barrier.wait()
                resource = finder.find('other_member.bin')
                path = resource.file_path
                # Every user must read the same, complete content.
                with resource.open() as stream:
                    self.assertEqual(stream.read(), b'first')
                results.append((resource, path))
            except Exception as exc:  # pragma: no cover - failure signal
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(user_count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(results), user_count)
        shared_path = results[0][1]
        # All users converge on one cached entry and one on-disk file.
        self.assertTrue(all(path == shared_path for _resource, path in results))
        self.assertEqual(self.cache.entry_count(), 1)
        self.assertEqual(self.cache.active_count(results[0][0]), user_count)
        self.assertEqual(len(self.extractions), 1)

        for index, (resource, _path) in enumerate(results):
            last = index == user_count - 1
            self.assertEqual(resource.release(), last)
        self.assertEqual(self.cache.entry_count(), 0)
        self.assertFalse(os.path.exists(os.path.dirname(shared_path)))


class ZipResourceTestCase(DistlibTestCase):

    def setUp(self):
        sys.path.insert(0, os.path.join(HERE, 'foo.zip'))

    def tearDown(self):
        sys.path.pop(0)

    def test_existing_resource(self):
        f = finder('foo')
        r = f.find('foo_resource.bin')
        self.assertTrue(r)
        self.assertEqual(r.bytes, b'more_data\n')
        self.assertEqual(r.size, 10)
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'more_data\n')
        stream.close()
        # can access subpackage bar's resources using subdir path ...
        r = f.find('bar/bar_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)
        self.assertEqual(r.bytes, b'data\n')
        self.assertEqual(r.size, 5)
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'data\n')
        stream.close()

        r = f.find('bar')
        self.assertTrue(r)
        self.assertTrue(r.is_container)
        self.assertRaises(AttributeError, attrgetter('bytes'), r)
        self.assertRaises(AttributeError, attrgetter('size'), r)
        self.assertRaises(AttributeError, attrgetter('file_path'), r)
        f = finder('foo.bar')
        r = f.find('bar_resource.bin')
        self.assertTrue(r)
        self.assertEqual(r.bytes, b'data\n')
        self.assertEqual(r.size, 5)
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'data\n')
        stream.close()

    def test_nonexistent_resource(self):
        f = finder('foo')
        r = f.find('no_such_resource.bin')
        self.assertIsNone(r)

    def test_non_package(self):
        self.assertRaises(DistlibException, finder, 'foo.bar.baz')

    def test_contents(self):
        f = finder('foo')
        r = f.find('foo_resource.bin')
        self.assertTrue(r)
        self.assertRaises(AttributeError, attrgetter('resources'), r)
        r = f.find('bar')
        self.assertTrue(r)
        expected = set(('bar_resource.bin', 'baz.py', '__init__.py'))
        self.assertEqual(r.resources, expected)

    def test_root_resources(self):
        f = finder('foo')
        r = f.find('')
        self.assertTrue(r)
        self.assertTrue(r.is_container)
        expected = set(('foo_resource.bin', 'bar', '__init__.py'))
        self.assertEqual(r.resources, expected)

    def test_dir_in_zip(self):
        sys.path[0] = '%s/lib' % os.path.join(HERE, 'bar.zip')
        f = finder('barbar')
        self.assertIsNone(f.find('readme.txt'))
        r = f.find('bar_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)
        f = finder('barbar.baz')
        r = f.find('baz_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)

    def test_finder_for_path(self):
        f = finder_for_path(sys.path[0])
        r = f.find('')
        self.assertIsNotNone(r)
        self.assertTrue(r.is_container)
        p = os.path.join(sys.path[0], 'foo')
        f = finder_for_path(p)
        r = f.find('')
        self.assertIsNotNone(r)
        self.assertTrue(r.is_container)

    def test_iterator(self):
        f = finder('foo')
        iterator = f.iterator('')
        actual = set([(r.name, r.is_container) for r in iterator])
        expected = set([('', True), ('foo_resource.bin', False), ('bar/bar_resource.bin', False), ('bar/baz.py', False),
                        ('__init__.py', False), ('bar', True), ('bar/__init__.py', False)])
        self.assertEqual(actual, expected)
        iterator = f.iterator('bar')
        actual = set([(r.name, r.is_container) for r in iterator])
        expected = set([('bar/baz.py', False), ('bar', True), ('bar/bar_resource.bin', False),
                        ('bar/__init__.py', False)])
        self.assertEqual(actual, expected)
        iterator = f.iterator('bar/bar_resource.bin')
        actual = set([(r.name, r.is_container) for r in iterator])
        self.assertEqual(actual, set([('bar/bar_resource.bin', False)]))

    def _make_directory_zip(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory)
        archive = os.path.join(directory, 'resources.zip')
        with zipfile.ZipFile(archive, 'w') as zf:
            for name in ('empty/', 'empty-sibling.txt', 'implicit/data.txt',
                         'nested/empty/', 'populated/', 'populated/data.txt', 'zempty/'):
                zf.writestr(name, b'')
        return archive

    def test_empty_directories(self):
        f = finder_for_path(self._make_directory_zip())
        for name in ('empty', 'nested/empty', 'zempty'):
            r = f.find(name)
            self.assertIsNotNone(r)
            self.assertTrue(r.is_container)
            self.assertEqual(r.resources, set())

    def test_empty_directories_with_separator(self):
        f = finder_for_path(self._make_directory_zip())
        for name in ('empty/', 'nested/empty/', 'zempty/'):
            r = f.find(name)
            self.assertIsNotNone(r)
            self.assertTrue(r.is_container)
            self.assertEqual(r.resources, set())

    def test_directory_prefix(self):
        archive = self._make_directory_zip()
        for prefix, expected in (('empty', set()), ('nested', set(['empty']))):
            f = finder_for_path(os.path.join(archive, prefix))
            r = f.find('')
            self.assertIsNotNone(r)
            self.assertTrue(r.is_container)
            self.assertEqual(r.resources, expected)
        r = f.find('empty')
        self.assertIsNotNone(r)
        self.assertTrue(r.is_container)
        self.assertEqual(r.resources, set())

    def test_directory_boundaries(self):
        f = finder_for_path(self._make_directory_zip())
        for name in ('implicit', 'populated'):
            for suffix in ('', '/'):
                r = f.find(name + suffix)
                self.assertIsNotNone(r)
                self.assertTrue(r.is_container)
                self.assertEqual(r.resources, set(['data.txt']))
        for name in ('empty-sibling.txt', 'implicit/data.txt', 'populated/data.txt'):
            self.assertFalse(f.find(name).is_container)
        for name in ('missing', 'empty-sibling', 'empty/missing', 'nested/missing', 'zempty/missing'):
            self.assertIsNone(f.find(name))
            self.assertIsNone(f.find(name + '/'))

    def test_iterator_with_empty_directories(self):
        f = finder_for_path(self._make_directory_zip())
        actual = set((r.name, r.is_container) for r in f.iterator(''))
        expected = set([('', True), ('empty', True), ('empty-sibling.txt', False),
                        ('implicit', True), ('implicit/data.txt', False), ('nested', True),
                        ('nested/empty', True), ('populated', True), ('populated/data.txt', False),
                        ('zempty', True)])
        self.assertEqual(actual, expected)


class FileResourceTestCase(DistlibTestCase):

    def setUp(self):
        sys.path.insert(0, HERE)

    def tearDown(self):
        sys.path.pop(0)

    @unittest.skipIf(IN_GITHUB_WORKFLOW, 'This test is end-of-line dependent')
    def test_existing_resource(self):
        f = finder('foofoo')
        r = f.find('foo_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)
        self.assertEqual(r.bytes, b'more_data\n')
        self.assertEqual(r.size, 10)
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'more_data\n')
        stream.close()
        r = f.find('bar')
        self.assertTrue(r)
        self.assertTrue(r.is_container)
        self.assertRaises(AttributeError, attrgetter('bytes'), r)
        self.assertRaises(AttributeError, attrgetter('size'), r)
        f = finder('foofoo.bar')
        r = f.find('bar_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)
        self.assertEqual(r.bytes, b'data\n')
        self.assertEqual(r.size, 5)
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'data\n')
        stream.close()

    def test_nonexistent_resource(self):
        f = finder('foofoo')
        r = f.find('no_such_resource.bin')
        self.assertIsNone(r)

    # def test_escaping_resource(self):
        # f = finder('foofoo')
        # escapes = (
            # '../included.json',
            # '../../tests/included.json',
            # 'bar/../../included.json',
        # )
        # for path in escapes:
            # with self.assertRaises(DistlibException) as ctx:
                # r = f.find(path)
            # self.assertIn('Resource name escapes package:', str(ctx.exception))
        # # Allow a non-escaping resource which happens to have .. in it
        # r = f.find('bar/../bar/bar_resource.bin')
        # self.assertTrue(r)

    def test_contents(self):
        f = finder('foofoo')
        r = f.find('foo_resource.bin')
        self.assertTrue(r)
        self.assertRaises(AttributeError, attrgetter('resources'), r)
        r = f.find('bar')
        self.assertTrue(r)
        expected = set(('bar_resource.bin', 'baz.py', '__init__.py'))
        self.assertEqual(r.resources, expected)

    def test_root_resources(self):
        f = finder('foofoo')
        r = f.find('')
        self.assertTrue(r)
        self.assertTrue(r.is_container)
        expected = set(('foo_resource.bin', 'bar', '__init__.py', 'nested'))
        self.assertEqual(r.resources, expected)

    @unittest.skipIf(IN_GITHUB_WORKFLOW, 'This test is end-of-line dependent')
    def test_nested(self):
        f = finder('foofoo')
        r = f.find('nested/nested_resource.bin')
        self.assertTrue(r)
        self.assertFalse(r.is_container)
        self.assertEqual(r.bytes, b'nested data\n')
        stream = r.as_stream()
        self.assertEqual(stream.read(), b'nested data\n')
        stream.close()
        r = f.find('nested')
        self.assertTrue(r)
        self.assertTrue(r.is_container)
        self.assertTrue(r)
        self.assertEqual(r.resources, set(['nested_resource.bin']))

    @unittest.skipIf(sys.version_info[0] != 2, 'This test on Python 2 only')
    def test_bytes_path(self):
        f = finder('foofoo')
        for path in 'foo/b\xe7r', b'foo/b\xe7r':
            self.assertEqual(type(f._make_path(path)), type(path))

    def test_iterator(self):
        f = finder('foofoo')
        iterator = f.iterator('')
        actual = set([(r.name, r.is_container) for r in iterator])
        expected = set([
            ('', True),
            ('nested/nested_resource.bin', False),
            ('bar', True),
            ('__init__.py', False),
            ('nested', True),
            ('bar/bar_resource.bin', False),
            ('bar/__init__.py', False),
            ('bar/baz.py', False),
            ('foo_resource.bin', False),
        ])
        self.assertEqual(actual, expected)
        iterator = f.iterator('bar')
        actual = set([(r.name, r.is_container) for r in iterator])
        expected = set([('bar/baz.py', False), ('bar', True), ('bar/bar_resource.bin', False),
                        ('bar/__init__.py', False)])
        self.assertEqual(actual, expected)
        iterator = f.iterator('bar/bar_resource.bin')
        actual = set([(r.name, r.is_container) for r in iterator])
        self.assertEqual(actual, set([('bar/bar_resource.bin', False)]))


class FileResourceIterationTestCase(DistlibTestCase):

    def setUp(self):
        self.workdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.workdir)
        with open(os.path.join(self.workdir, 'keep.txt'), 'wb') as stream:
            stream.write(b'keep')

    @unittest.skipIf(os.name != 'posix', 'Test requires symbolic links')
    def test_iterator_dangling_symlink(self):
        os.symlink(os.path.join(self.workdir, 'missing'), os.path.join(self.workdir, 'link'))
        f = finder_for_path(self.workdir)
        self.assertEqual(set(r.name for r in f.iterator('')), set(['', 'keep.txt']))

    def test_iterator_disappearing_child(self):
        path = os.path.join(self.workdir, 'removed.txt')
        with open(path, 'wb') as stream:
            stream.write(b'removed')
        f = finder_for_path(self.workdir)
        get_resources = f.get_resources

        def disappearing_resources(resource):
            names = get_resources(resource)
            os.remove(path)
            return names

        f.get_resources = disappearing_resources
        self.assertEqual(set(r.name for r in f.iterator('')), set(['', 'keep.txt']))


class CacheTestCase(DistlibTestCase):

    def test_base(self):
        cache = ResourceCache()
        expected = os.path.join(get_cache_base(), str('resource-cache'))
        self.assertEqual(expected, cache.base)
        self.assertTrue(os.path.isdir(expected))

    def test_filepath(self):
        import distlib.resources as resources_module
        # Use a short, writable cache base: archive-derived prefix names can be
        # long, and the default base is especially deep on some platforms.
        cache_base = os.path.join(os.path.dirname(HERE), '.legacy-resource-cache')
        original_cache = resources_module.cache
        resources_module.cache = ResourceCache(cache_base)
        self.addCleanup(setattr, resources_module, 'cache', original_cache)
        self.addCleanup(shutil.rmtree, cache_base, True)
        path = os.path.join(HERE, 'foo.zip')
        sys.path.insert(0, path)
        self.addCleanup(sys.path.remove, path)
        sys.path.insert(0, HERE)
        self.addCleanup(sys.path.remove, HERE)
        path = '%s/lib' % os.path.join(HERE, 'bar.zip')
        sys.path.insert(0, path)
        self.addCleanup(sys.path.remove, path)

        cases = (('foo', 'foo_resource.bin'), ('foo', 'bar/bar_resource.bin'), ('foofoo', 'bar/bar_resource.bin'),
                 ('barbar', 'bar_resource.bin'), ('barbar.baz', 'baz_resource.bin'))

        for pkg, path in cases:
            f = finder(pkg)
            r = f.find(path)
            fp = r.file_path
            with open(fp, 'rb') as df:
                data = df.read()
            self.assertEqual(data, r.bytes)
            r.release()


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
