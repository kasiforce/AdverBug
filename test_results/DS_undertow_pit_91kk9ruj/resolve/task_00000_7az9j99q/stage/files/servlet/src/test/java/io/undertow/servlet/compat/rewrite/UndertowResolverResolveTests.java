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

package io.undertow.servlet.compat.rewrite;

import static org.easymock.EasyMock.expect;
import static org.easymock.EasyMock.niceMock;
import static org.easymock.EasyMock.replay;
import static org.easymock.EasyMock.strictMock;
import static org.easymock.EasyMock.verify;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.lang.reflect.Field;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;
import java.util.concurrent.atomic.AtomicReference;

import jakarta.servlet.ServletContext;
import jakarta.servlet.http.HttpServletRequest;

import io.undertow.server.HttpServerExchange;
import io.undertow.server.ServerConnection;
import io.undertow.servlet.handlers.ServletRequestContext;
import io.undertow.util.DateUtils;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.xnio.OptionMap;
import org.xnio.Xnio;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;

/**
 * Behavioural tests for {@link UndertowResolver#resolve(String)}.
 *
 * <p>The HTTP request and the servlet request context are controlled test doubles, while the
 * {@link HttpServerExchange} is a real instance backed by a real XNIO I/O thread so that the
 * date related variables are resolved exactly as in production.</p>
 */
class UndertowResolverResolveTests {

    private static XnioWorker worker;
    private static XnioIoThread ioThread;

    private HttpServletRequest request;
    private ServletRequestContext servletRequestContext;
    private HttpServerExchange exchange;
    private UndertowResolver resolver;

    @BeforeAll
    static void startWorker() throws Exception {
        worker = Xnio.getInstance().createWorker(OptionMap.EMPTY);
        ioThread = worker.getIoThread();
    }

    @AfterAll
    static void stopWorker() throws Exception {
        if (worker != null) {
            worker.shutdownNow();
            worker.awaitTermination();
        }
    }

    @BeforeEach
    void setUp() {
        request = niceMock(HttpServletRequest.class);
        servletRequestContext = niceMock(ServletRequestContext.class);

        ServerConnection connection = niceMock(ServerConnection.class);
        expect(connection.getIoThread()).andStubReturn(ioThread);
        replay(connection);
        exchange = new HttpServerExchange(connection);

        expect(servletRequestContext.getExchange()).andStubReturn(exchange);
        replay(servletRequestContext);

        resolver = new UndertowResolver(servletRequestContext, request);
    }

    /**
     * Puts the request mock into replay state. All expectations for a test must be recorded
     * before this method is invoked.
     */
    private UndertowResolver replayRequest() {
        replay(request);
        return resolver;
    }

    // ---------------------------------------------------------------- headers

    @Test
    void resolvesUserAgentHeader() {
        expect(request.getHeader("user-agent")).andReturn("Mozilla/5.0 test-agent");
        assertEquals("Mozilla/5.0 test-agent", replayRequest().resolve("HTTP_USER_AGENT"));
        verify(request);
    }

    @Test
    void resolvesRefererHeader() {
        expect(request.getHeader("referer")).andReturn("http://example.com/from");
        assertEquals("http://example.com/from", replayRequest().resolve("HTTP_REFERER"));
        verify(request);
    }

    @Test
    void resolvesCookieHeader() {
        expect(request.getHeader("cookie")).andReturn("SESSION=abc123; theme=dark");
        assertEquals("SESSION=abc123; theme=dark", replayRequest().resolve("HTTP_COOKIE"));
        verify(request);
    }

    @Test
    void resolvesForwardedHeader() {
        expect(request.getHeader("forwarded")).andReturn("for=192.0.2.60;proto=http;by=203.0.113.43");
        assertEquals("for=192.0.2.60;proto=http;by=203.0.113.43",
                replayRequest().resolve("HTTP_FORWARDED"));
        verify(request);
    }

    @Test
    void resolvesProxyConnectionHeader() {
        expect(request.getHeader("proxy-connection")).andReturn("keep-alive");
        assertEquals("keep-alive", replayRequest().resolve("HTTP_PROXY_CONNECTION"));
        verify(request);
    }

    @Test
    void resolvesAcceptHeader() {
        expect(request.getHeader("accept")).andReturn("text/html,application/xhtml+xml");
        assertEquals("text/html,application/xhtml+xml", replayRequest().resolve("HTTP_ACCEPT"));
        verify(request);
    }

    @Test
    void missingHeaderIsResolvedAsNull() {
        expect(request.getHeader("accept")).andReturn(null);
        assertNull(replayRequest().resolve("HTTP_ACCEPT"));
        verify(request);
    }

    // -------------------------------------------------------------- HTTP_HOST

    @Test
    void hostHeaderPortIsStripped() {
        expect(request.getHeader("host")).andReturn("example.com:8080");
        assertEquals("example.com", replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    @Test
    void hostHeaderWithoutPortIsReturnedUnchanged() {
        expect(request.getHeader("host")).andReturn("example.com");
        assertEquals("example.com", replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    @Test
    void absentHostHeaderIsResolvedAsNull() {
        expect(request.getHeader("host")).andReturn(null);
        assertNull(replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    @Test
    void emptyHostHeaderIsResolvedAsEmptyString() {
        expect(request.getHeader("host")).andReturn("");
        assertEquals("", replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    @Test
    void hostHeaderStartingWithColonIsTruncatedToEmptyString() {
        expect(request.getHeader("host")).andReturn(":8080");
        assertEquals("", replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    @Test
    void hostHeaderIsTruncatedAtTheFirstColonOnly() {
        expect(request.getHeader("host")).andReturn("example.com:8080:extra");
        assertEquals("example.com", replayRequest().resolve("HTTP_HOST"));
        verify(request);
    }

    // ------------------------------------------------------------ remote info

    @Test
    void resolvesRemoteAddress() {
        expect(request.getRemoteAddr()).andReturn("192.0.2.10");
        assertEquals("192.0.2.10", replayRequest().resolve("REMOTE_ADDR"));
        verify(request);
    }

    @Test
    void resolvesRemoteHost() {
        expect(request.getRemoteHost()).andReturn("client.example.com");
        assertEquals("client.example.com", replayRequest().resolve("REMOTE_HOST"));
        verify(request);
    }

    @Test
    void resolvesRemotePortAsString() {
        expect(request.getRemotePort()).andReturn(45678);
        assertEquals("45678", replayRequest().resolve("REMOTE_PORT"));
        verify(request);
    }

    @Test
    void resolvesUnspecifiedRemotePortAsNegativeString() {
        expect(request.getRemotePort()).andReturn(-1);
        assertEquals("-1", replayRequest().resolve("REMOTE_PORT"));
        verify(request);
    }

    @Test
    void resolvesRemoteUser() {
        expect(request.getRemoteUser()).andReturn("alice");
        assertEquals("alice", replayRequest().resolve("REMOTE_USER"));
        verify(request);
    }

    @Test
    void resolvesRemoteUserAsNullWhenUnauthenticated() {
        expect(request.getRemoteUser()).andReturn(null);
        assertNull(replayRequest().resolve("REMOTE_USER"));
        verify(request);
    }

    @Test
    void resolvesRemoteIdentFromTheRemoteUser() {
        expect(request.getRemoteUser()).andReturn("ident-user");
        assertEquals("ident-user", replayRequest().resolve("REMOTE_IDENT"));
        verify(request);
    }

    // --------------------------------------------------------- request basics

    @Test
    void resolvesRequestMethod() {
        expect(request.getMethod()).andReturn("POST");
        assertEquals("POST", replayRequest().resolve("REQUEST_METHOD"));
        verify(request);
    }

    @Test
    void resolvesRequestUri() {
        expect(request.getRequestURI()).andReturn("/app/servlet/path");
        assertEquals("/app/servlet/path", replayRequest().resolve("REQUEST_URI"));
        verify(request);
    }

    @Test
    void resolvesTheRequestAsMethodUriAndProtocol() {
        expect(request.getMethod()).andReturn("GET");
        expect(request.getRequestURI()).andReturn("/app/servlet/path");
        expect(request.getProtocol()).andReturn("HTTP/1.1");
        assertEquals("GET /app/servlet/path HTTP/1.1", replayRequest().resolve("THE_REQUEST"));
        verify(request);
    }

    @Test
    void resolvesRequestFilenameFromPathTranslated() {
        expect(request.getPathTranslated()).andReturn("/opt/tomcat/webapps/real/file.jsp");
        assertEquals("/opt/tomcat/webapps/real/file.jsp",
                replayRequest().resolve("REQUEST_FILENAME"));
        verify(request);
    }

    @Test
    void resolvesRequestFilenameAsNullWhenNotTranslated() {
        expect(request.getPathTranslated()).andReturn(null);
        assertNull(replayRequest().resolve("REQUEST_FILENAME"));
        verify(request);
    }

    @Test
    void resolvesServerProtocol() {
        expect(request.getProtocol()).andReturn("HTTP/2.0");
        assertEquals("HTTP/2.0", replayRequest().resolve("SERVER_PROTOCOL"));
        verify(request);
    }

    @Test
    void resolvesServerSoftwareAsTomcatWithoutConsultingTheRequest() {
        HttpServletRequest untouchedRequest = strictMock(HttpServletRequest.class);
        replay(untouchedRequest);
        UndertowResolver strictResolver =
                new UndertowResolver(servletRequestContext, untouchedRequest);

        assertEquals("tomcat", strictResolver.resolve("SERVER_SOFTWARE"));
        verify(untouchedRequest);
    }

    // --------------------------------------------------------- servlet context

    @Test
    void resolvesScriptFilenameUsingServletContextRealPath() {
        ServletContext servletContext = niceMock(ServletContext.class);
        expect(request.getServletPath()).andStubReturn("/index.jsp");
        expect(request.getServletContext()).andStubReturn(servletContext);
        expect(servletContext.getRealPath("/index.jsp"))
                .andStubReturn("/srv/app/root/index.jsp");
        replay(servletContext);
        assertEquals("/srv/app/root/index.jsp", replayRequest().resolve("SCRIPT_FILENAME"));
        verify(servletContext);
    }

    @Test
    void resolvesScriptFilenameAsNullWhenRealPathIsUnavailable() {
        ServletContext servletContext = niceMock(ServletContext.class);
        expect(request.getServletPath()).andStubReturn("/index.jsp");
        expect(request.getServletContext()).andStubReturn(servletContext);
        expect(servletContext.getRealPath("/index.jsp")).andStubReturn(null);
        replay(servletContext);
        assertNull(replayRequest().resolve("SCRIPT_FILENAME"));
        verify(servletContext);
    }

    @Test
    void resolvesDocumentRootUsingServletContextRealPathOfSlash() {
        ServletContext servletContext = niceMock(ServletContext.class);
        expect(request.getServletContext()).andStubReturn(servletContext);
        expect(servletContext.getRealPath("/")).andStubReturn("/srv/app/root");
        replay(servletContext);
        assertEquals("/srv/app/root", replayRequest().resolve("DOCUMENT_ROOT"));
        verify(servletContext);
    }

    @Test
    void resolvesContextPath() {
        expect(request.getContextPath()).andReturn("/app");
        assertEquals("/app", replayRequest().resolve("CONTEXT_PATH"));
        verify(request);
    }

    @Test
    void resolvesRootContextPathAsEmptyString() {
        expect(request.getContextPath()).andReturn("");
        assertEquals("", replayRequest().resolve("CONTEXT_PATH"));
        verify(request);
    }

    @Test
    void resolvesServletPath() {
        expect(request.getServletPath()).andReturn("/servlet/Test");
        assertEquals("/servlet/Test", replayRequest().resolve("SERVLET_PATH"));
        verify(request);
    }

    @Test
    void resolvesServletPathAsEmptyStringWhenNull() {
        expect(request.getServletPath()).andReturn(null);
        assertEquals("", replayRequest().resolve("SERVLET_PATH"));
        verify(request);
    }

    @Test
    void resolvesPathInfo() {
        expect(request.getPathInfo()).andReturn("/extra/path");
        assertEquals("/extra/path", replayRequest().resolve("PATH_INFO"));
        verify(request);
    }

    @Test
    void resolvesPathInfoAsEmptyStringWhenNull() {
        expect(request.getPathInfo()).andReturn(null);
        assertEquals("", replayRequest().resolve("PATH_INFO"));
        verify(request);
    }

    @Test
    void resolvesQueryString() {
        expect(request.getQueryString()).andReturn("a=1&b=2");
        assertEquals("a=1&b=2", replayRequest().resolve("QUERY_STRING"));
        verify(request);
    }

    @Test
    void resolvesQueryStringAsEmptyStringWhenNull() {
        expect(request.getQueryString()).andReturn(null);
        assertEquals("", replayRequest().resolve("QUERY_STRING"));
        verify(request);
    }

    @Test
    void resolvesAuthType() {
        expect(request.getAuthType()).andReturn("BASIC");
        assertEquals("BASIC", replayRequest().resolve("AUTH_TYPE"));
        verify(request);
    }

    @Test
    void resolvesAuthTypeAsNullWhenNoAuthenticationWasPerformed() {
        expect(request.getAuthType()).andReturn(null);
        assertNull(replayRequest().resolve("AUTH_TYPE"));
        verify(request);
    }

    // ------------------------------------------------------------ local server

    @Test
    void resolvesServerNameFromLocalName() {
        expect(request.getLocalName()).andReturn("server.example.com");
        assertEquals("server.example.com", replayRequest().resolve("SERVER_NAME"));
        verify(request);
    }

    @Test
    void resolvesServerAddressFromLocalAddr() {
        expect(request.getLocalAddr()).andReturn("127.0.0.1");
        assertEquals("127.0.0.1", replayRequest().resolve("SERVER_ADDR"));
        verify(request);
    }

    @Test
    void resolvesServerPortAsString() {
        expect(request.getLocalPort()).andReturn(8443);
        assertEquals("8443", replayRequest().resolve("SERVER_PORT"));
        verify(request);
    }

    // ------------------------------------------------------------ exchange data

    @Test
    void resolvesRequestPathFromTheExchangeRelativePath() {
        exchange.setRelativePath("/relative/request/path");
        assertEquals("/relative/request/path", replayRequest().resolve("REQUEST_PATH"));
    }

    @Test
    void resolvesRequestPathAsNullWhenRelativePathIsNotSet() {
        exchange.setRelativePath(null);
        assertNull(replayRequest().resolve("REQUEST_PATH"));
    }

    // ------------------------------------------------------------------- https

    @Test
    void resolvesHttpsOnForSecureRequests() {
        expect(request.isSecure()).andReturn(true);
        assertEquals("on", replayRequest().resolve("HTTPS"));
        verify(request);
    }

    @Test
    void resolvesHttpsOffForPlainRequests() {
        expect(request.isSecure()).andReturn(false);
        assertEquals("off", replayRequest().resolve("HTTPS"));
        verify(request);
    }

    // -------------------------------------------------------------- time parts

    @Test
    void resolvesTimeYear() {
        assertCurrentCalendarValue("TIME_YEAR", Calendar.YEAR);
    }

    @Test
    void resolvesTimeMonth() {
        assertCurrentCalendarValue("TIME_MON", Calendar.MONTH);
    }

    @Test
    void resolvesTimeDay() {
        assertCurrentCalendarValue("TIME_DAY", Calendar.DAY_OF_MONTH);
    }

    @Test
    void resolvesTimeHour() {
        assertCurrentCalendarValue("TIME_HOUR", Calendar.HOUR_OF_DAY);
    }

    @Test
    void resolvesTimeMinute() {
        assertCurrentCalendarValue("TIME_MIN", Calendar.MINUTE);
    }

    @Test
    void resolvesTimeSecond() {
        assertCurrentCalendarValue("TIME_SEC", Calendar.SECOND);
    }

    @Test
    void resolvesTimeDayOfWeek() {
        assertCurrentCalendarValue("TIME_WDAY", Calendar.DAY_OF_WEEK);
    }

    @Test
    void resolvesTimeToCurrentRfc1123Date() throws Exception {
        clearCachedDateString();
        long before = System.currentTimeMillis();
        String value = replayRequest().resolve("TIME");
        long after = System.currentTimeMillis();

        assertNotNull(value);
        SimpleDateFormat format = new SimpleDateFormat("EEE, dd MMM yyyy HH:mm:ss z", Locale.US);
        format.setTimeZone(TimeZone.getTimeZone("GMT"));
        Date parsed = format.parse(value);
        assertNotNull(parsed);
        // The rendered date has second precision, hence the small tolerance.
        assertTrue(parsed.getTime() >= before - 2000L && parsed.getTime() <= after,
                "Expected the TIME variable to reflect the current date but was: " + value);
    }

    // ------------------------------------------------------------ unknown keys

    @Test
    void unresolvedKeyIsResolvedAsNull() {
        assertNull(replayRequest().resolve("SERVER_ADMIN"));
    }

    @Test
    void unsupportedApiVersionKeyIsResolvedAsNull() {
        assertNull(replayRequest().resolve("API_VERSION"));
    }

    @Test
    void unsupportedSubrequestKeyIsResolvedAsNull() {
        assertNull(replayRequest().resolve("IS_SUBREQ"));
    }

    @Test
    void emptyKeyIsResolvedAsNull() {
        assertNull(replayRequest().resolve(""));
    }

    @Test
    void unknownKeyWithLowercaseNameIsResolvedAsNull() {
        assertNull(replayRequest().resolve("http_user_agent"));
    }

    @Test
    void nullKeyIsRejectedWithNullPointerException() {
        assertThrows(NullPointerException.class, () -> replayRequest().resolve(null));
    }

    // ---------------------------------------------------------------- helpers

    private void assertCurrentCalendarValue(String key, int calendarField) {
        String before = String.valueOf(Calendar.getInstance().get(calendarField));
        String value = replayRequest().resolve(key);
        String after = String.valueOf(Calendar.getInstance().get(calendarField));
        assertNotNull(value);
        assertTrue(value.equals(before) || value.equals(after),
                "Expected " + key + " to be either " + before + " or " + after + " but was " + value);
    }

    /**
     * Drops the process wide cached date string so that the TIME variable has to be rendered
     * from the current clock instead of a value cached by another test.
     */
    private static void clearCachedDateString() throws ReflectiveOperationException {
        Field field = DateUtils.class.getDeclaredField("cachedDateString");
        field.setAccessible(true);
        ((AtomicReference<?>) field.get(null)).set(null);
    }
}
