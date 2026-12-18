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

package io.undertow.server;

import io.undertow.UndertowOptions;
import io.undertow.util.BadRequestException;
import io.undertow.util.ParameterLimitException;
import io.undertow.util.UrlDecodeException;
import org.easymock.EasyMock;
import org.junit.jupiter.api.Test;
import org.xnio.OptionMap;

import java.nio.charset.StandardCharsets;
import java.util.Deque;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Tests for {@link Connectors#setExchangeRequestPath(HttpServerExchange, String, String, boolean, boolean, boolean, StringBuilder, int)}.
 */
public class ConnectorsSetExchangeRequestPathTests {

    private static final String UTF_8 = StandardCharsets.UTF_8.name();
    private static final int NO_LIMIT = 1000;

    private static HttpServerExchange exchange(boolean allowUnescapedCharactersInUrl) {
        final OptionMap options = OptionMap.builder()
                .set(UndertowOptions.ALLOW_UNESCAPED_CHARACTERS_IN_URL, allowUnescapedCharactersInUrl)
                .getMap();
        final ServerConnection connection = EasyMock.createMock(ServerConnection.class);
        EasyMock.expect(connection.getUndertowOptions()).andReturn(options).anyTimes();
        EasyMock.replay(connection);
        return new HttpServerExchange(connection);
    }

    private static void setPath(HttpServerExchange exchange, String path, boolean decode,
                                boolean decodeQueryString, boolean decodeSlash, int maxParameters)
            throws ParameterLimitException, BadRequestException {
        Connectors.setExchangeRequestPath(exchange, path, UTF_8, decode, decodeQueryString,
                decodeSlash, new StringBuilder(), maxParameters);
    }

    private static void setPath(HttpServerExchange exchange, String path, boolean decode,
                                boolean decodeQueryString) throws ParameterLimitException, BadRequestException {
        setPath(exchange, path, decode, decodeQueryString, false, NO_LIMIT);
    }

    private static void assertQueryParam(HttpServerExchange exchange, String name, String expected) {
        final Deque<String> values = exchange.getQueryParameters().get(name);
        assertNotNull(values, "Missing query parameter " + name);
        assertEquals(1, values.size(), "Unexpected number of values for query parameter " + name);
        assertEquals(expected, values.getFirst());
    }

    private static void assertPathParam(HttpServerExchange exchange, String name, String expected) {
        final Deque<String> values = exchange.getPathParameters().get(name);
        assertNotNull(values, "Missing path parameter " + name);
        assertEquals(1, values.size(), "Unexpected number of values for path parameter " + name);
        assertEquals(expected, values.getFirst());
    }

    @Test
    public void plainPathIsStoredAsPathRelativePathAndUri() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/foo/bar", true, true);

        assertEquals("/foo/bar", exchange.getRequestPath());
        assertEquals("/foo/bar", exchange.getRelativePath());
        assertEquals("/foo/bar", exchange.getRequestURI());
        assertEquals("", exchange.getQueryString());
        assertTrue(exchange.getQueryParameters().isEmpty());
        assertTrue(exchange.getPathParameters().isEmpty());
    }

    @Test
    public void percentEncodedPathIsDecodedButUriRemainsEncodedWhenUnescapedCharactersAreNotAllowed() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/foo%20bar", true, true);

        assertEquals("/foo bar", exchange.getRequestPath());
        assertEquals("/foo bar", exchange.getRelativePath());
        assertEquals("/foo%20bar", exchange.getRequestURI());
        assertEquals("", exchange.getQueryString());
    }

    @Test
    public void plusInPathIsNotDecodedToSpace() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a+b", true, true);

        assertEquals("/a+b", exchange.getRequestPath());
        assertEquals("/a+b", exchange.getRequestURI());
    }

    @Test
    public void decodeFalseKeepsEncodedPathButStillAllowsQueryStringDecoding() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a%20b?x=%31", false, true);

        assertEquals("/a%20b", exchange.getRequestPath());
        assertEquals("/a%20b", exchange.getRelativePath());
        assertEquals("/a%20b", exchange.getRequestURI());
        assertEquals("x=%31", exchange.getQueryString());
        assertQueryParam(exchange, "x", "1");
        // No decoded query string is recorded when the path was not decoded and unescaped characters are disallowed.
        assertEquals("x=%31", exchange.getDecodedQueryString());
    }

    @Test
    public void simpleQueryStringIsParsedAndExposed() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/foo/bar?a=b&c=d", true, true);

        assertEquals("/foo/bar", exchange.getRequestPath());
        assertEquals("/foo/bar", exchange.getRequestURI());
        assertEquals("a=b&c=d", exchange.getQueryString());
        assertEquals("a=b&c=d", exchange.getDecodedQueryString());
        assertQueryParam(exchange, "a", "b");
        assertQueryParam(exchange, "c", "d");
    }

    @Test
    public void queryStringValuesAreFormDecoded() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a?q=a+b%20c", true, true);

        assertEquals("q=a+b%20c", exchange.getQueryString());
        assertQueryParam(exchange, "q", "a b c");
    }

    @Test
    public void decodeQueryStringFalseLeavesQueryValuesEncoded() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a?x=%31", true, false);

        assertEquals("x=%31", exchange.getQueryString());
        assertQueryParam(exchange, "x", "%31");
    }

    @Test
    public void encodedPathBeforeQueryIsDecodedWhileUriStaysEncoded() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a%20b?x=1", true, true);

        assertEquals("/a b", exchange.getRequestPath());
        assertEquals("/a b", exchange.getRelativePath());
        assertEquals("/a%20b", exchange.getRequestURI());
        assertEquals("x=1", exchange.getQueryString());
        assertQueryParam(exchange, "x", "1");
    }

    @Test
    public void emptyQueryStringIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a?", true, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a", exchange.getRequestURI());
        assertEquals("", exchange.getQueryString());
        assertTrue(exchange.getQueryParameters().isEmpty());
    }

    @Test
    public void emptyPathWithQueryIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "?x=1", true, true);

        assertEquals("", exchange.getRequestPath());
        assertEquals("", exchange.getRelativePath());
        assertEquals("", exchange.getRequestURI());
        assertEquals("x=1", exchange.getQueryString());
        assertQueryParam(exchange, "x", "1");
    }

    @Test
    public void unescapedCharactersAllowedDecodesPathAndUriAndQueryString() throws Exception {
        final HttpServerExchange exchange = exchange(true);

        setPath(exchange, "/a%20b?x=%31", true, true);

        assertEquals("/a b", exchange.getRequestPath());
        assertEquals("/a b", exchange.getRelativePath());
        assertEquals("/a b", exchange.getRequestURI());
        assertEquals("x=%31", exchange.getQueryString());
        assertEquals("x=1", exchange.getDecodedQueryString());
        assertQueryParam(exchange, "x", "1");
    }

    @Test
    public void unescapedCharactersAllowedDecodesQueryOnlyWhenPathNeedsNoDecoding() throws Exception {
        final HttpServerExchange exchange = exchange(true);

        setPath(exchange, "/a?x=%31", true, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a", exchange.getRequestURI());
        assertEquals("x=%31", exchange.getQueryString());
        assertEquals("x=1", exchange.getDecodedQueryString());
        assertQueryParam(exchange, "x", "1");
    }

    @Test
    public void decodedQueryStringDoesNotAffectQueryParameterDecodingFlag() throws Exception {
        final HttpServerExchange exchange = exchange(true);

        setPath(exchange, "/a?x=%31", true, false);

        assertEquals("x=%31", exchange.getQueryString());
        assertEquals("x=1", exchange.getDecodedQueryString());
        assertQueryParam(exchange, "x", "%31");
    }

    @Test
    public void rawSpaceIsRejectedWhenUnescapedCharactersAreNotAllowed() {
        final HttpServerExchange exchange = exchange(false);

        assertThrows(BadRequestException.class, () -> setPath(exchange, "/a b", true, true));
    }

    @Test
    public void rawSpaceIsAcceptedWhenUnescapedCharactersAreAllowed() throws Exception {
        final HttpServerExchange exchange = exchange(true);

        setPath(exchange, "/a b", true, true);

        assertEquals("/a b", exchange.getRequestPath());
        assertEquals("/a b", exchange.getRequestURI());
    }

    @Test
    public void pathParameterIsParsedAndRemovedFromRequestPath() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/foo;jsessionid=abc/bar", true, true);

        assertEquals("/foo/bar", exchange.getRequestPath());
        assertEquals("/foo/bar", exchange.getRelativePath());
        assertEquals("/foo;jsessionid=abc/bar", exchange.getRequestURI());
        assertPathParam(exchange, "jsessionid", "abc");
        assertEquals("", exchange.getQueryString());
    }

    @Test
    public void multiplePathParametersAreParsed() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a;x=1;y=2", true, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a;x=1;y=2", exchange.getRequestURI());
        assertPathParam(exchange, "x", "1");
        assertPathParam(exchange, "y", "2");
    }

    @Test
    public void pathParametersAndQueryStringTogetherAreParsed() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a;x=1?foo=bar", true, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a;x=1", exchange.getRequestURI());
        assertEquals("foo=bar", exchange.getQueryString());
        assertPathParam(exchange, "x", "1");
        assertQueryParam(exchange, "foo", "bar");
    }

    @Test
    public void pathParameterValuesAreDecodedWhenDecodeIsTrue() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a;k=%31", true, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a;k=%31", exchange.getRequestURI());
        assertPathParam(exchange, "k", "1");
    }

    @Test
    public void pathParameterValuesStayEncodedWhenDecodeIsFalse() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a;k=%31", false, true);

        assertEquals("/a", exchange.getRequestPath());
        assertEquals("/a;k=%31", exchange.getRequestURI());
        assertPathParam(exchange, "k", "%31");
    }

    @Test
    public void encodedPathSectionNeededForPathParameterIsDecoded() throws Exception {
        final HttpServerExchange exchange = exchange(true);

        setPath(exchange, "/a%20b;x=1/rest", true, true);

        assertEquals("/a b/rest", exchange.getRequestPath());
        assertEquals("/a b/rest", exchange.getRelativePath());
        assertEquals("/a%20b;x=1/rest", exchange.getRequestURI());
        assertPathParam(exchange, "x", "1");
    }

    @Test
    public void encodedSlashIsDecodedOnlyWhenSlashDecodingIsEnabled() throws Exception {
        final HttpServerExchange withoutSlashDecoding = exchange(false);
        setPath(withoutSlashDecoding, "/a%2Fb", true, true, false, NO_LIMIT);
        assertEquals("/a%2Fb", withoutSlashDecoding.getRequestPath());
        assertEquals("/a%2Fb", withoutSlashDecoding.getRequestURI());

        final HttpServerExchange withSlashDecoding = exchange(false);
        setPath(withSlashDecoding, "/a%2Fb", true, true, true, NO_LIMIT);
        assertEquals("/a/b", withSlashDecoding.getRequestPath());
        assertEquals("/a%2Fb", withSlashDecoding.getRequestURI());
    }

    @Test
    public void decodeUsesTheSuppliedCharset() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        Connectors.setExchangeRequestPath(exchange, "/%C3%A9", UTF_8, true, true, false,
                new StringBuilder(), NO_LIMIT);

        assertEquals("/\u00e9", exchange.getRequestPath());
        assertEquals("/%C3%A9", exchange.getRequestURI());
    }

    @Test
    public void malformedPercentEncodingFailsDecoding() {
        final HttpServerExchange exchange = exchange(false);

        assertThrows(UrlDecodeException.class, () -> setPath(exchange, "/a%zz", true, true));
    }

    @Test
    public void queryParameterCountAtTheLimitIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a?x=1", true, true, false, 1);

        assertQueryParam(exchange, "x", "1");
    }

    @Test
    public void pathParameterCountAtTheLimitIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        setPath(exchange, "/a;x=1", true, true, false, 1);

        assertPathParam(exchange, "x", "1");
    }

    @Test
    public void exceedingTheQueryParameterLimitThrows() {
        final HttpServerExchange exchange = exchange(false);

        assertThrows(ParameterLimitException.class,
                () -> setPath(exchange, "/a?x=1&y=2", true, true, false, 1));
    }

    @Test
    public void exceedingThePathParameterLimitThrows() {
        final HttpServerExchange exchange = exchange(false);

        assertThrows(ParameterLimitException.class,
                () -> setPath(exchange, "/a;x=1;y=2", true, true, false, 1));
    }

    @Test
    public void encodedPathBeforePathParametersStaysEncodedInUriWhenUnescapedCharactersAreDisallowed() throws Exception {
        final HttpServerExchange exchange = exchange(false);

        // With unescaped characters disallowed, the intermediate URI set while parsing path parameters
        // must stay encoded, and the final request URI is the original encoded path.
        setPath(exchange, "/x%20y;p=1", true, true);

        assertEquals("/x y", exchange.getRequestPath());
        assertEquals("/x%20y;p=1", exchange.getRequestURI());
        assertPathParam(exchange, "p", "1");
        assertFalse(exchange.getQueryParameters().containsKey("p"));
    }
}
