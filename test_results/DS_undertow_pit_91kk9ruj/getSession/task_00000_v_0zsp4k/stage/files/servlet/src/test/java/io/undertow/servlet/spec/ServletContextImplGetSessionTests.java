/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2024 Red Hat, Inc., and individual contributors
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
package io.undertow.servlet.spec;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.lang.reflect.Proxy;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executor;

import io.undertow.security.api.AuthenticationMechanism;
import io.undertow.server.HttpHandler;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.ServerConnection;
import io.undertow.server.session.Session;
import io.undertow.server.session.SessionConfig;
import io.undertow.server.session.SessionManager;
import io.undertow.server.session.SessionManagerStatistics;
import io.undertow.server.session.SessionReferenceConfig;
import io.undertow.servlet.api.Deployment;
import io.undertow.servlet.api.DeploymentInfo;
import io.undertow.servlet.api.DeploymentManager;
import io.undertow.servlet.api.ServletContainer;
import io.undertow.servlet.api.ServletDispatcher;
import io.undertow.servlet.api.ThreadSetupHandler;
import io.undertow.servlet.core.ApplicationListeners;
import io.undertow.servlet.core.ErrorPages;
import io.undertow.servlet.core.ManagedFilters;
import io.undertow.servlet.core.ManagedServlets;
import io.undertow.servlet.handlers.ServletPathMatches;
import io.undertow.servlet.handlers.ServletRequestContext;
import jakarta.servlet.ServletResponse;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/**
 * Tests for the session lookup/creation contract exposed by
 * {@link ServletContextImpl#getSession(ServletContextImpl, HttpServerExchange, boolean)} and its public
 * {@link ServletContextImpl#getSession(HttpServerExchange, boolean)} entry point.
 */
class ServletContextImplGetSessionTests {

    private RecordingSessionConfig sessionConfig;
    private TestSessionManager sessionManager;
    private TestServletContainer servletContainer;
    private TestDeployment deployment;
    private ServletContextImpl servletContext;
    private HttpServerExchange exchange;

    @BeforeEach
    void setUp() {
        sessionConfig = new RecordingSessionConfig();
        sessionManager = new TestSessionManager();
        servletContainer = new TestServletContainer();

        DeploymentInfo deploymentInfo = new DeploymentInfo()
                .setDeploymentName("test.war")
                .setContextPath("/test")
                .setSessionConfigWrapper((config, deployment) -> sessionConfig);
        deployment = new TestDeployment(deploymentInfo, sessionManager, servletContainer);
        servletContext = new ServletContextImpl(servletContainer, deployment);
        deployment.servletContext = servletContext;
        servletContext.initDone();

        exchange = new HttpServerExchange((ServerConnection) null);
    }

    @AfterEach
    void tearDown() {
        ServletRequestContext.clearCurrentServletAttachments();
    }

    @Test
    void existingSessionIsWrappedAndCachedForSubsequentLookups() {
        TestSession underlyingSession = new TestSession("session-1");
        sessionManager.addLookupResult(underlyingSession);

        HttpSessionImpl first = servletContext.getSession(exchange, false);

        assertNotNull(first);
        assertEquals("session-1", first.getId());
        assertSame(servletContext, first.getServletContext());
        assertSame(servletContext.getSessionConfig(), sessionManager.lastLookupConfig);
        assertSame(exchange, sessionManager.lastLookupExchange);
        assertEquals(0, sessionManager.getCreateCount());

        // The second lookup must use the exchange attachment rather than consulting the manager again.
        HttpSessionImpl second = servletContext.getSession(exchange, false);

        assertSame(first, second);
        assertEquals(1, sessionManager.getLookupCount());
    }

    @Test
    void invalidCachedSessionIsDiscardedAndReplaced() {
        TestSession firstSession = new TestSession("old-session");
        TestSession replacement = new TestSession("new-session");
        sessionManager.addLookupResult(firstSession);
        sessionManager.addLookupResult(null);
        sessionManager.addLookupResult(replacement);

        HttpSessionImpl first = servletContext.getSession(exchange, false);
        assertNotNull(first);
        assertEquals("old-session", first.getId());

        firstSession.setInvalid(true);
        assertNull(servletContext.getSession(exchange, false));
        assertEquals(2, sessionManager.getLookupCount());

        HttpSessionImpl refreshed = servletContext.getSession(exchange, false);

        assertNotNull(refreshed);
        assertEquals("new-session", refreshed.getId());
        assertEquals(3, sessionManager.getLookupCount());
        assertEquals(0, sessionManager.getCreateCount());
    }

    @Test
    void createTrueReturnsExistingSessionWithoutConsultingResponse() {
        sessionManager.addLookupResult(new TestSession("existing-session"));

        // No request context is attached: this branch must not inspect response state.
        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("existing-session", result.getId());
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(0, sessionManager.getCreateCount());
        assertEquals(0, sessionConfig.findSessionIdCalls);
    }

    @Test
    void cachedSessionIsReturnedForCreateTrueWithoutConsultingResponse() {
        sessionManager.addLookupResult(new TestSession("cached-session"));
        HttpSessionImpl first = servletContext.getSession(exchange, false);

        // No request context is attached: the cached value must be returned before response checks.
        HttpSessionImpl second = servletContext.getSession(exchange, true);

        assertNotNull(first);
        assertSame(first, second);
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(0, sessionManager.getCreateCount());
    }

    @Test
    void noSessionWithoutCreateReturnsNullAndDoesNotTouchCreationState() {
        attachRequestContext(exchange, false);

        HttpSessionImpl result = servletContext.getSession(exchange, false);

        assertNull(result);
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(0, sessionManager.getCreateCount());
        assertEquals(0, sessionConfig.findSessionIdCalls);
        assertNull(exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
    }

    @Test
    void createWithNoExistingSessionCreatesAndAttachesNewSession() {
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        TestSession created = new TestSession("created-session");
        sessionManager.addCreateResult(created);

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("created-session", result.getId());
        assertSame(servletContext, result.getServletContext());
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(1, sessionManager.getCreateCount());
        assertSame(exchange, sessionManager.lastCreateExchange);
        assertSame(servletContext.getSessionConfig(), sessionManager.lastCreateConfig);

        assertEquals(Boolean.TRUE, exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
        assertNull(exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID));
    }

    @Test
    void createdSessionIsCachedForLaterCalls() {
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("only-once"));

        HttpSessionImpl first = servletContext.getSession(exchange, true);
        HttpSessionImpl second = servletContext.getSession(exchange, true);

        assertNotNull(first);
        assertSame(first, second);
        assertEquals("only-once", first.getId());
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(1, sessionManager.getCreateCount());
    }

    @Test
    void createAfterCommittedResponseIsRejectedByDefault() {
        attachRequestContext(exchange, true);
        sessionManager.addLookupResult(null);

        IllegalStateException exception = assertThrows(IllegalStateException.class,
                () -> servletContext.getSession(exchange, true));

        assertTrue(exception.getMessage().contains("does not permit session creation after response was committed"));
        assertEquals(1, sessionManager.getLookupCount());
        assertEquals(0, sessionManager.getCreateCount());
        assertEquals(0, sessionConfig.findSessionIdCalls);
        assertNull(exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
    }

    @Test
    void createAfterCommittedResponseIsAllowedForOrphanSessionEnabledDeployment() {
        deployment.deploymentInfo.setOrphanSessionAllowed(true);
        attachRequestContext(exchange, true);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("orphan-session"));

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("orphan-session", result.getId());
        assertEquals(1, sessionManager.getCreateCount());
        assertEquals(Boolean.TRUE, exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
    }

    @Test
    void existingSessionIdIsClearedBeforeCreatingWhenOtherManagersAreNotChecked() {
        sessionConfig.sessionId = "stale-session";
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("fresh-session"));

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("fresh-session", result.getId());
        assertEquals(List.of("stale-session"), sessionConfig.clearedSessionIds);
        assertEquals(Boolean.TRUE, exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
        assertEquals("stale-session", exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID));
        // The invalidated id is hidden from the configuration passed to createSession.
        assertNull(sessionManager.lastCreateConfig.findSessionId(exchange));
    }

    @Test
    void existingSessionIdFoundInAnotherManagerIsNotCleared() {
        deployment.deploymentInfo.setCheckOtherSessionManagers(true);
        sessionConfig.sessionId = "shared-session";
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("local-session"));

        TestSessionManager otherManager = new TestSessionManager();
        otherManager.sessionsById.put("shared-session", new TestSession("shared-session"));
        TestDeployment otherDeployment = new TestDeployment(new DeploymentInfo(), otherManager, servletContainer);
        servletContainer.addDeploymentManager("other.war", new TestDeploymentManager(otherDeployment));

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("local-session", result.getId());
        assertTrue(sessionConfig.clearedSessionIds.isEmpty());
        assertEquals("shared-session", exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID));
    }

    @Test
    void existingSessionIdMissingFromOtherManagersIsCleared() {
        deployment.deploymentInfo.setCheckOtherSessionManagers(true);
        sessionConfig.sessionId = "unknown-session";
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("new-session"));

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("new-session", result.getId());
        assertEquals(List.of("unknown-session"), sessionConfig.clearedSessionIds);
        assertEquals("unknown-session", exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID));
    }

    @Test
    void preRecordedRequestedSessionIdIsNotOverwritten() {
        sessionConfig.sessionId = "stale-session";
        attachRequestContext(exchange, false);
        exchange.putAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET, Boolean.TRUE);
        exchange.putAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID, "original-requested-id");
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(new TestSession("new-session"));

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals(List.of("stale-session"), sessionConfig.clearedSessionIds);
        assertEquals(Boolean.TRUE, exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID_SET));
        assertEquals("original-requested-id", exchange.getAttachment(HttpServletRequestImpl.REQUESTED_SESSION_ID));
    }

    @Test
    void createRaceThatLosesToAnotherSessionReturnsTheExistingSession() {
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        TestSession concurrentSession = new TestSession("concurrent-session");
        sessionManager.addLookupResult(concurrentSession);
        sessionManager.createFailure = new IllegalStateException("session already exists");

        HttpSessionImpl result = servletContext.getSession(exchange, true);

        assertNotNull(result);
        assertEquals("concurrent-session", result.getId());
        assertEquals(2, sessionManager.getLookupCount());
        assertEquals(1, sessionManager.getCreateCount());
        assertSame(servletContext.getSessionConfig(), sessionManager.lastLookupConfig);
    }

    @Test
    void createRaceWithoutRecoverableSessionPropagatesIllegalStateException() {
        attachRequestContext(exchange, false);
        sessionManager.addLookupResult(null);
        sessionManager.addLookupResult(null);
        IllegalStateException failure = new IllegalStateException("cannot create session");
        sessionManager.createFailure = failure;

        IllegalStateException thrown = assertThrows(IllegalStateException.class,
                () -> servletContext.getSession(exchange, true));

        assertSame(failure, thrown);
        assertEquals(2, sessionManager.getLookupCount());
        assertEquals(1, sessionManager.getCreateCount());
    }

    @Test
    void crossContextLookupWithoutCreateUsesOriginalContextSessionConfig() {
        TestDeployment originalDeployment = newSiblingDeployment("/original");
        TestSession sharedSession = new TestSession("cross-session");
        sessionManager.addLookupResult(sharedSession);

        HttpSessionImpl result = servletContext.getSession(originalDeployment.servletContext, exchange, false);

        assertNotNull(result);
        assertEquals("cross-session", result.getId());
        assertSame(servletContext, result.getServletContext());
        assertSame(originalDeployment.servletContext.getSessionConfig(), sessionManager.lastLookupConfig);
        assertEquals(0, sessionManager.getCreateCount());
    }

    @Test
    void crossContextCreateReusesSessionCreatedForTopLevelContext() {
        TestDeployment originalDeployment = newSiblingDeployment("/original");
        attachRequestContext(exchange, false);

        TestSession topLevelSession = new TestSession("top-level-session");
        TestSession sharedSession = new TestSession("top-level-session");
        sessionManager.addLookupResult(null); // initial lookup for this context
        sessionManager.addLookupResult(null); // lookup made by the top-level context
        sessionManager.addLookupResult(sharedSession); // lookup using the top-level reference id
        sessionManager.addCreateResult(topLevelSession);

        HttpSessionImpl result = servletContext.getSession(originalDeployment.servletContext, exchange, true);

        assertNotNull(result);
        assertEquals("top-level-session", result.getId());
        assertSame(servletContext, result.getServletContext());
        assertEquals(3, sessionManager.getLookupCount());
        assertEquals(1, sessionManager.getCreateCount());
        assertSame(originalDeployment.servletContext.getSessionConfig(), sessionManager.lookupConfigs.get(0));
        SessionConfig referenceConfig = sessionManager.lookupConfigs.get(2);
        assertInstanceOf(SessionReferenceConfig.class, referenceConfig);
        assertEquals("top-level-session", referenceConfig.findSessionId(exchange));
    }

    @Test
    void crossContextCreateUsesTopLevelReferenceIdWhenNoSharedSessionExists() {
        TestDeployment originalDeployment = newSiblingDeployment("/original");
        attachRequestContext(exchange, false);

        TestSession topLevelSession = new TestSession("top-level-session");
        TestSession newlyCreated = new TestSession("derived-session");
        sessionManager.addLookupResult(null);
        sessionManager.addLookupResult(null);
        sessionManager.addLookupResult(null);
        sessionManager.addCreateResult(topLevelSession);
        sessionManager.addCreateResult(newlyCreated);

        HttpSessionImpl result = servletContext.getSession(originalDeployment.servletContext, exchange, true);

        assertNotNull(result);
        assertEquals("derived-session", result.getId());
        assertSame(servletContext, result.getServletContext());
        assertEquals(3, sessionManager.getLookupCount());
        assertEquals(2, sessionManager.getCreateCount());
        SessionConfig referenceConfig = sessionManager.createConfigs.get(1);
        assertInstanceOf(SessionReferenceConfig.class, referenceConfig);
        assertEquals("top-level-session", referenceConfig.findSessionId(exchange));
        assertFalse(sessionConfig.clearedSessionIds.contains("top-level-session"));
    }

    private TestDeployment newSiblingDeployment(String contextPath) {
        DeploymentInfo originalInfo = new DeploymentInfo()
                .setDeploymentName(contextPath.substring(1) + ".war")
                .setContextPath(contextPath)
                .setSessionConfigWrapper((config, deployment) -> new RecordingSessionConfig());
        TestDeployment originalDeployment = new TestDeployment(originalInfo, sessionManager, servletContainer);
        ServletContextImpl originalContext = new ServletContextImpl(servletContainer, originalDeployment);
        originalDeployment.servletContext = originalContext;
        originalContext.initDone();
        return originalDeployment;
    }

    private void attachRequestContext(HttpServerExchange exchange, boolean responseCommitted) {
        ServletRequestContext requestContext = new ServletRequestContext(deployment, null, null, null);
        requestContext.setServletResponse(servletResponse(responseCommitted));
        exchange.putAttachment(ServletRequestContext.ATTACHMENT_KEY, requestContext);
    }

    private static ServletResponse servletResponse(boolean committed) {
        return (ServletResponse) Proxy.newProxyInstance(
                ServletContextImplGetSessionTests.class.getClassLoader(),
                new Class<?>[]{ServletResponse.class},
                (proxy, method, args) -> {
                    if (method.getName().equals("isCommitted")) {
                        return committed;
                    }
                    if (method.getDeclaringClass() == Object.class) {
                        if (method.getName().equals("toString")) {
                            return "TestServletResponse[committed=" + committed + "]";
                        }
                        if (method.getName().equals("hashCode")) {
                            return System.identityHashCode(proxy);
                        }
                        if (method.getName().equals("equals")) {
                            return proxy == args[0];
                        }
                    }
                    Class<?> returnType = method.getReturnType();
                    if (returnType == boolean.class) {
                        return false;
                    }
                    if (returnType == int.class) {
                        return 0;
                    }
                    if (returnType == long.class) {
                        return 0L;
                    }
                    if (returnType == void.class) {
                        return null;
                    }
                    return null;
                });
    }

    private static final class RecordingSessionConfig implements SessionConfig {

        private String sessionId;
        private int findSessionIdCalls;
        private final List<String> clearedSessionIds = new ArrayList<>();
        private final List<String> setSessionIds = new ArrayList<>();
        private final List<String> rewrittenIds = new ArrayList<>();

        @Override
        public void setSessionId(HttpServerExchange exchange, String sessionId) {
            setSessionIds.add(sessionId);
            this.sessionId = sessionId;
        }

        @Override
        public void clearSession(HttpServerExchange exchange, String sessionId) {
            clearedSessionIds.add(sessionId);
        }

        @Override
        public String findSessionId(HttpServerExchange exchange) {
            findSessionIdCalls++;
            return sessionId;
        }

        @Override
        public SessionCookieSource sessionCookieSource(HttpServerExchange exchange) {
            return SessionCookieSource.NONE;
        }

        @Override
        public String rewriteUrl(String originalUrl, String sessionId) {
            rewrittenIds.add(sessionId);
            return originalUrl;
        }
    }

    private static final class TestSessionManager implements SessionManager {

        private final List<Session> lookupResults = new ArrayList<>();
        private int lookupIndex;
        private final List<SessionConfig> lookupConfigs = new ArrayList<>();
        private final List<HttpServerExchange> lookupExchanges = new ArrayList<>();
        private final List<Session> createResults = new ArrayList<>();
        private int createIndex;
        private final List<SessionConfig> createConfigs = new ArrayList<>();
        private final List<HttpServerExchange> createExchanges = new ArrayList<>();
        private final Map<String, Session> sessionsById = new LinkedHashMap<>();
        private RuntimeException createFailure;

        private SessionConfig lastLookupConfig;
        private HttpServerExchange lastLookupExchange;
        private SessionConfig lastCreateConfig;
        private HttpServerExchange lastCreateExchange;

        void addLookupResult(Session session) {
            lookupResults.add(session);
        }

        void addCreateResult(Session session) {
            createResults.add(session);
        }

        int getLookupCount() {
            return lookupConfigs.size();
        }

        int getCreateCount() {
            return createConfigs.size();
        }

        @Override
        public String getDeploymentName() {
            return "test";
        }

        @Override
        public void start() {
        }

        @Override
        public void stop() {
        }

        @Override
        public Session createSession(HttpServerExchange serverExchange, SessionConfig sessionCookieConfig) {
            createExchanges.add(serverExchange);
            createConfigs.add(sessionCookieConfig);
            lastCreateExchange = serverExchange;
            lastCreateConfig = sessionCookieConfig;
            if (createFailure != null) {
                throw createFailure;
            }
            int index = createIndex++;
            if (index < createResults.size()) {
                return createResults.get(index);
            }
            return new TestSession("generated-" + index);
        }

        @Override
        public Session getSession(HttpServerExchange serverExchange, SessionConfig sessionCookieConfig) {
            lookupExchanges.add(serverExchange);
            lookupConfigs.add(sessionCookieConfig);
            lastLookupExchange = serverExchange;
            lastLookupConfig = sessionCookieConfig;
            int index = lookupIndex++;
            if (index < lookupResults.size()) {
                return lookupResults.get(index);
            }
            return null;
        }

        @Override
        public Session getSession(String sessionId) {
            return sessionsById.get(sessionId);
        }

        @Override
        public void registerSessionListener(io.undertow.server.session.SessionListener listener) {
        }

        @Override
        public void removeSessionListener(io.undertow.server.session.SessionListener listener) {
        }

        @Override
        public void setDefaultSessionTimeout(int timeout) {
        }

        @Override
        public Set<String> getTransientSessions() {
            return Collections.emptySet();
        }

        @Override
        public Set<String> getActiveSessions() {
            return Collections.emptySet();
        }

        @Override
        public Set<String> getAllSessions() {
            return new LinkedHashSet<>(sessionsById.keySet());
        }

        @Override
        public SessionManagerStatistics getStatistics() {
            return null;
        }
    }

    private static final class TestSession implements Session {

        private final String id;
        private final Map<String, Object> attributes = new LinkedHashMap<>();
        private final long creationTime = 1234L;
        private volatile boolean invalid;
        private int maxInactiveInterval;

        TestSession(String id) {
            this.id = id;
        }

        void setInvalid(boolean invalid) {
            this.invalid = invalid;
        }

        @Override
        public String getId() {
            return id;
        }

        @Override
        public SessionManager getSessionManager() {
            return null;
        }

        @Override
        public void requestDone(HttpServerExchange serverExchange) {
        }

        @Override
        public long getCreationTime() {
            return creationTime;
        }

        @Override
        public long getLastAccessedTime() {
            return creationTime;
        }

        @Override
        public void setMaxInactiveInterval(int interval) {
            this.maxInactiveInterval = interval;
        }

        @Override
        public int getMaxInactiveInterval() {
            return maxInactiveInterval;
        }

        @Override
        public Object getAttribute(String name) {
            return attributes.get(name);
        }

        @Override
        public Set<String> getAttributeNames() {
            return new LinkedHashSet<>(attributes.keySet());
        }

        @Override
        public Object setAttribute(String name, Object value) {
            return attributes.put(name, value);
        }

        @Override
        public Object removeAttribute(String name) {
            return attributes.remove(name);
        }

        @Override
        public void invalidate(HttpServerExchange exchange) {
            invalid = true;
        }

        @Override
        public String changeSessionId(HttpServerExchange exchange, SessionConfig config) {
            return id;
        }

        @Override
        public boolean isInvalid() {
            return invalid;
        }
    }

    private static final class TestDeployment implements Deployment {

        private final DeploymentInfo deploymentInfo;
        private final SessionManager sessionManager;
        private final ServletContainer servletContainer;
        private ServletContextImpl servletContext;

        TestDeployment(DeploymentInfo deploymentInfo, SessionManager sessionManager, ServletContainer servletContainer) {
            this.deploymentInfo = deploymentInfo;
            this.sessionManager = sessionManager;
            this.servletContainer = servletContainer;
        }

        @Override
        public DeploymentInfo getDeploymentInfo() {
            return deploymentInfo;
        }

        @Override
        public ServletContainer getServletContainer() {
            return servletContainer;
        }

        @Override
        public ApplicationListeners getApplicationListeners() {
            throw new UnsupportedOperationException();
        }

        @Override
        public ManagedServlets getServlets() {
            throw new UnsupportedOperationException();
        }

        @Override
        public ManagedFilters getFilters() {
            throw new UnsupportedOperationException();
        }

        @Override
        public ServletContextImpl getServletContext() {
            return servletContext;
        }

        @Override
        public HttpHandler getHandler() {
            throw new UnsupportedOperationException();
        }

        @Override
        public ServletPathMatches getServletPaths() {
            throw new UnsupportedOperationException();
        }

        @Override
        public <T, C> ThreadSetupHandler.Action<T, C> createThreadSetupAction(ThreadSetupHandler.Action<T, C> target) {
            return target;
        }

        @Override
        public ErrorPages getErrorPages() {
            throw new UnsupportedOperationException();
        }

        @Override
        public Map<String, String> getMimeExtensionMappings() {
            return Collections.emptyMap();
        }

        @Override
        public ServletDispatcher getServletDispatcher() {
            throw new UnsupportedOperationException();
        }

        @Override
        public SessionManager getSessionManager() {
            return sessionManager;
        }

        @Override
        public Executor getExecutor() {
            return null;
        }

        @Override
        public Executor getAsyncExecutor() {
            return null;
        }

        @Override
        @Deprecated
        public Charset getDefaultCharset() {
            return StandardCharsets.UTF_8;
        }

        @Override
        public Charset getDefaultRequestCharset() {
            return StandardCharsets.UTF_8;
        }

        @Override
        public Charset getDefaultResponseCharset() {
            return StandardCharsets.UTF_8;
        }

        @Override
        public List<AuthenticationMechanism> getAuthenticationMechanisms() {
            return Collections.emptyList();
        }

        @Override
        public DeploymentManager.State getDeploymentState() {
            return DeploymentManager.State.DEPLOYED;
        }

        @Override
        public Set<String> tryAddServletMappings(io.undertow.servlet.api.ServletInfo servletInfo, String... urlPatterns) {
            return Collections.emptySet();
        }
    }

    private static final class TestServletContainer implements ServletContainer {

        private final Map<String, DeploymentManager> deployments = new LinkedHashMap<>();

        void addDeploymentManager(String name, DeploymentManager deploymentManager) {
            deployments.put(name, deploymentManager);
        }

        @Override
        public Collection<String> listDeployments() {
            return new ArrayList<>(deployments.keySet());
        }

        @Override
        public DeploymentManager addDeployment(DeploymentInfo deployment) {
            throw new UnsupportedOperationException();
        }

        @Override
        public DeploymentManager getDeployment(String deploymentName) {
            return deployments.get(deploymentName);
        }

        @Override
        public void removeDeployment(DeploymentInfo deploymentInfo) {
            throw new UnsupportedOperationException();
        }

        @Override
        public DeploymentManager getDeploymentByPath(String uripath) {
            return null;
        }
    }

    private static final class TestDeploymentManager implements DeploymentManager {

        private final Deployment deployment;

        TestDeploymentManager(Deployment deployment) {
            this.deployment = deployment;
        }

        @Override
        public void deploy() {
            throw new UnsupportedOperationException();
        }

        @Override
        public HttpHandler start() {
            throw new UnsupportedOperationException();
        }

        @Override
        public void stop() {
            throw new UnsupportedOperationException();
        }

        @Override
        public void undeploy() {
            throw new UnsupportedOperationException();
        }

        @Override
        public State getState() {
            return State.DEPLOYED;
        }

        @Override
        public Deployment getDeployment() {
            return deployment;
        }
    }
}
