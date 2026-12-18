/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2025 Red Hat, Inc., and individual contributors
 * as indicated by the @author tags.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

package io.undertow.server.handlers.resource;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.File;
import java.io.IOException;
import java.lang.reflect.Field;
import java.net.URL;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import io.undertow.io.IoCallback;
import io.undertow.io.Sender;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.handlers.cache.DirectBufferCache;
import io.undertow.server.handlers.cache.LRUCache;
import io.undertow.util.ETag;
import io.undertow.util.MimeMappings;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

/**
 * Tests for {@link CachingResourceManager#getResource(String)}.
 */
@Tag("io.undertow.testutils.category.UnitTest")
class CachingResourceManagerGetResourceTests {

    private static final int METADATA_CACHE_SIZE = 16;
    private static final long MAX_FILE_SIZE = 1024L;
    private static final int POSITIVE_MAX_AGE = 60_000;

    @Test
    void nullPathReturnsNullWithoutConsultingUnderlyingManager() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_EXPIRY);

        assertNull(manager.getResource(null));
        assertTrue(underlying.requestedPaths.isEmpty());
    }

    @Test
    void leadingSlashIsRemovedBeforeLookingUpAndCachingTheResource() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        TestResource underlyingResource = new TestResource("images/logo.png", "logo-key",
                new Date(1_000L), 17L);
        underlying.put("images/logo.png", underlyingResource);
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_EXPIRY);

        CachedResource result = manager.getResource("/images/logo.png");

        assertNotNull(result);
        assertEquals(List.of("images/logo.png"), underlying.requestedPaths);
        assertSame(result, manager.getResource("images/logo.png"));
        assertEquals(List.of("images/logo.png"), underlying.requestedPaths);
    }

    @Test
    void rootSlashIsNormalizedToTheEmptyLookupPath() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        underlying.put("", new TestResource("", "root-key", new Date(2_000L), 3L));
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_EXPIRY);

        CachedResource result = manager.getResource("/");

        assertNotNull(result);
        assertEquals(List.of(""), underlying.requestedPaths);
        assertEquals("", result.getPath());
    }

    @Test
    void existingResourceIsWrappedAndReturnedFromCache() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        Date lastModified = new Date(10_000L);
        TestResource underlyingResource = new TestResource("assets/app.js", "app-key", lastModified, 42L);
        underlyingResource.name = "app.js";
        underlying.put("assets/app.js", underlyingResource);
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);

        CachedResource first = manager.getResource("assets/app.js");

        assertNotNull(first);
        assertNotSame(underlyingResource, first);
        assertEquals("assets/app.js", first.getPath());
        assertEquals("app.js", first.getName());
        assertEquals(lastModified, first.getLastModified());
        assertEquals(42L, first.getContentLength());
        assertEquals("app-key", first.getCacheKey());

        CachedResource second = manager.getResource("assets/app.js");
        assertSame(first, second);
        assertEquals(List.of("assets/app.js"), underlying.requestedPaths);
    }

    @Test
    void missingResourceIsNotCachedWhenMetadataCachingIsDisabled() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_CACHING);

        assertNull(manager.getResource("missing.txt"));
        assertNull(manager.getResource("missing.txt"));

        assertEquals(List.of("missing.txt", "missing.txt"), underlying.requestedPaths);
    }

    @Test
    void existingResourceIsReturnedButNotCachedWhenMetadataCachingIsDisabled() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        underlying.put("uncached.txt", new TestResource("uncached.txt", "uncached-key",
                new Date(2_500L), 4L));
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_CACHING);

        CachedResource first = manager.getResource("uncached.txt");
        CachedResource second = manager.getResource("uncached.txt");

        assertNotNull(first);
        assertNotNull(second);
        assertNotSame(first, second);
        assertEquals(List.of("uncached.txt", "uncached.txt"), underlying.requestedPaths);
    }

    @Test
    void missingResourceIsNegativelyCachedWhenExpiryIsDisabled() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, CachingResourceManager.MAX_AGE_NO_EXPIRY);

        assertNull(manager.getResource("late.txt"));
        underlying.put("late.txt", new TestResource("late.txt", "late-key", new Date(3_000L), 1L));

        assertNull(manager.getResource("late.txt"));
        assertEquals(List.of("late.txt"), underlying.requestedPaths);

        manager.invalidate("late.txt");
        assertNotNull(manager.getResource("late.txt"));
        assertEquals(List.of("late.txt", "late.txt"), underlying.requestedPaths);
    }

    @Test
    void missingResourceIsNegativelyCachedForPositiveMaxAge() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);

        assertNull(manager.getResource("not-ready.txt"));
        underlying.put("not-ready.txt", new TestResource("not-ready.txt", "ready-key",
                new Date(4_000L), 1L));

        assertNull(manager.getResource("not-ready.txt"));
        assertEquals(List.of("not-ready.txt"), underlying.requestedPaths);
    }

    @Test
    void expiredNegativeMarkerIsRecheckedAndNewResourceIsCached() throws Exception {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);

        assertNull(manager.getResource("appears-later.txt"));
        expireNegativeCacheEntry(manager, "appears-later.txt");
        underlying.put("appears-later.txt", new TestResource("appears-later.txt", "later-key",
                new Date(5_000L), 11L));

        CachedResource recovered = manager.getResource("appears-later.txt");

        assertNotNull(recovered);
        assertEquals(List.of("appears-later.txt", "appears-later.txt", "appears-later.txt"),
                underlying.requestedPaths);
        assertSame(recovered, manager.getResource("appears-later.txt"));
        assertEquals(List.of("appears-later.txt", "appears-later.txt", "appears-later.txt"),
                underlying.requestedPaths);
    }

    @Test
    void expiredNegativeMarkerRemainsNegativeWhenResourceIsStillMissing() throws Exception {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);

        assertNull(manager.getResource("still-missing.txt"));
        expireNegativeCacheEntry(manager, "still-missing.txt");

        assertNull(manager.getResource("still-missing.txt"));
        assertEquals(List.of("still-missing.txt", "still-missing.txt"), underlying.requestedPaths);

        assertNull(manager.getResource("still-missing.txt"));
        assertEquals(List.of("still-missing.txt", "still-missing.txt"), underlying.requestedPaths);
    }

    @Test
    void staleCachedResourceIsInvalidatedAndRefetched() throws Exception {
        RecordingResourceManager underlying = new RecordingResourceManager();
        Date originalLastModified = new Date(20_000L);
        TestResource underlyingResource = new TestResource("changing.txt", "changing-key",
                originalLastModified, 9L);
        underlying.put("changing.txt", underlyingResource);
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);

        CachedResource first = manager.getResource("changing.txt");
        assertNotNull(first);
        expireCachedResourceValidity(first);

        Date updatedLastModified = new Date(originalLastModified.getTime() + 1_000L);
        underlyingResource.setLastModified(updatedLastModified);

        CachedResource second = manager.getResource("changing.txt");

        assertNotNull(second);
        assertNotSame(first, second);
        assertEquals(updatedLastModified, second.getLastModified());
        assertEquals(List.of("changing.txt", "changing.txt"), underlying.requestedPaths);
        assertSame(second, manager.getResource("changing.txt"));
        assertEquals(List.of("changing.txt", "changing.txt"), underlying.requestedPaths);
    }

    @Test
    void dataCacheEntryForFreshResourceIsRemovedLazily() throws IOException {
        RecordingResourceManager underlying = new RecordingResourceManager();
        TestResource underlyingResource = new TestResource("cached.txt", "cached-key",
                new Date(30_000L), 8L);
        underlying.put("cached.txt", underlyingResource);
        DirectBufferCache dataCache = new DirectBufferCache(64, 16, 64 * 16);
        CachingResourceManager manager = newManager(underlying, dataCache,
                CachingResourceManager.MAX_AGE_NO_EXPIRY);

        Object matchingKey = new CachedResource.CacheKey(manager, "cached-key");
        Object unrelatedKey = new CachedResource.CacheKey(manager, "unrelated-key");
        dataCache.add(matchingKey, 1, DirectBufferCache.MAX_AGE_NO_EXPIRY);
        dataCache.add(unrelatedKey, 1, DirectBufferCache.MAX_AGE_NO_EXPIRY);

        assertTrue(dataCache.getAllKeys().contains(matchingKey));
        assertTrue(dataCache.getAllKeys().contains(unrelatedKey));

        assertNotNull(manager.getResource("cached.txt"));

        assertFalse(dataCache.getAllKeys().contains(matchingKey));
        assertTrue(dataCache.getAllKeys().contains(unrelatedKey));
    }

    @Test
    void underlyingIOExceptionIsPropagatedWithoutCaching() throws Exception {
        RecordingResourceManager underlying = new RecordingResourceManager();
        CachingResourceManager manager = newManager(underlying, null, POSITIVE_MAX_AGE);
        IOException failure = new IOException("read failed");
        underlying.failure = failure;

        IOException thrown = assertThrows(IOException.class, () -> manager.getResource("broken.txt"));

        assertSame(failure, thrown);
        assertEquals(List.of("broken.txt"), underlying.requestedPaths);

        underlying.failure = null;
        underlying.put("broken.txt", new TestResource("broken.txt", "broken-key",
                new Date(40_000L), 2L));
        assertNotNull(manager.getResource("broken.txt"));
        assertEquals(List.of("broken.txt", "broken.txt"), underlying.requestedPaths);
    }

    private static CachingResourceManager newManager(RecordingResourceManager underlying,
            DirectBufferCache dataCache, int maxAge) {
        return new CachingResourceManager(METADATA_CACHE_SIZE, MAX_FILE_SIZE, dataCache,
                underlying, maxAge);
    }

    @Test
    void dataCacheEntryIsRemovedWhenAStaleCachedResourceIsInvalidated() throws Exception {
        RecordingResourceManager underlying = new RecordingResourceManager();
        Date originalLastModified = new Date(35_000L);
        TestResource underlyingResource = new TestResource("stale-cached.txt", "stale-cached-key",
                originalLastModified, 6L);
        underlying.put("stale-cached.txt", underlyingResource);
        DirectBufferCache dataCache = new DirectBufferCache(64, 16, 64 * 16);
        CachingResourceManager manager = newManager(underlying, dataCache, POSITIVE_MAX_AGE);

        CachedResource first = manager.getResource("stale-cached.txt");
        assertNotNull(first);
        Object dataCacheKey = new CachedResource.CacheKey(manager, "stale-cached-key");
        dataCache.add(dataCacheKey, 1, DirectBufferCache.MAX_AGE_NO_EXPIRY);
        assertTrue(dataCache.getAllKeys().contains(dataCacheKey));

        expireCachedResourceValidity(first);
        underlyingResource.setLastModified(new Date(originalLastModified.getTime() + 1_000L));

        assertNotNull(manager.getResource("stale-cached.txt"));
        assertFalse(dataCache.getAllKeys().contains(dataCacheKey));
    }

    private static void expireNegativeCacheEntry(CachingResourceManager manager, String path)
            throws Exception {
        Field cacheField = CachingResourceManager.class.getDeclaredField("cache");
        cacheField.setAccessible(true);
        @SuppressWarnings("unchecked")
        LRUCache<String, Object> cache = (LRUCache<String, Object>) cacheField.get(manager);

        Object marker = cache.get(path);
        assertNotNull(marker, "Expected a cached negative lookup marker");

        Field nextCheckField = marker.getClass().getDeclaredField("nextCheckTime");
        nextCheckField.setAccessible(true);
        nextCheckField.setLong(marker, System.currentTimeMillis() - 1L);
    }

    private static void expireCachedResourceValidity(CachedResource resource) throws Exception {
        Field nextMaxAgeCheckField = CachedResource.class.getDeclaredField("nextMaxAgeCheck");
        nextMaxAgeCheckField.setAccessible(true);
        nextMaxAgeCheckField.setLong(resource, System.currentTimeMillis() - 1L);
    }

    private static final class RecordingResourceManager implements ResourceManager {

        private final Map<String, Resource> resources = new HashMap<>();
        private final List<String> requestedPaths = new ArrayList<>();
        private IOException failure;

        private void put(String path, Resource resource) {
            resources.put(path, resource);
        }

        @Override
        public Resource getResource(String path) throws IOException {
            requestedPaths.add(path);
            if (failure != null) {
                throw failure;
            }
            return resources.get(path);
        }

        @Override
        public boolean isResourceChangeListenerSupported() {
            return false;
        }

        @Override
        public void registerResourceChangeListener(ResourceChangeListener listener) {
            throw new UnsupportedOperationException("Resource change listeners are not supported");
        }

        @Override
        public void removeResourceChangeListener(ResourceChangeListener listener) {
            throw new UnsupportedOperationException("Resource change listeners are not supported");
        }

        @Override
        public void close() {
        }
    }

    private static final class TestResource implements Resource {

        private final String path;
        private final String cacheKey;
        private final Long contentLength;
        private volatile Date lastModified;
        private String name;

        private TestResource(String path, String cacheKey, Date lastModified, Long contentLength) {
            this.path = path;
            this.cacheKey = cacheKey;
            this.lastModified = lastModified;
            this.contentLength = contentLength;
            this.name = path;
        }

        private void setLastModified(Date lastModified) {
            this.lastModified = lastModified;
        }

        @Override
        public String getPath() {
            return path;
        }

        @Override
        public Date getLastModified() {
            return lastModified;
        }

        @Override
        public String getLastModifiedString() {
            return null;
        }

        @Override
        public ETag getETag() {
            return null;
        }

        @Override
        public String getName() {
            return name;
        }

        @Override
        public boolean isDirectory() {
            return false;
        }

        @Override
        public List<Resource> list() {
            return Collections.emptyList();
        }

        @Override
        public String getContentType(MimeMappings mimeMappings) {
            return "application/octet-stream";
        }

        @Override
        public void serve(Sender sender, HttpServerExchange exchange, IoCallback completionCallback) {
            throw new UnsupportedOperationException("Not used by these tests");
        }

        @Override
        public Long getContentLength() {
            return contentLength;
        }

        @Override
        public String getCacheKey() {
            return cacheKey;
        }

        @Override
        public File getFile() {
            return null;
        }

        @Override
        public Path getFilePath() {
            return null;
        }

        @Override
        public File getResourceManagerRoot() {
            return null;
        }

        @Override
        public Path getResourceManagerRootPath() {
            return null;
        }

        @Override
        public URL getUrl() {
            return null;
        }
    }
}
