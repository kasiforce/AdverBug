package io.undertow.server.protocol.ajp;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

import io.undertow.security.impl.ExternalAuthenticationMechanism;
import io.undertow.server.HttpServerExchange;
import io.undertow.util.BadRequestException;
import io.undertow.util.Headers;
import io.undertow.util.HttpString;
import io.undertow.util.Methods;

import org.junit.jupiter.api.Test;

/**
 * Behavioural tests for {@link AjpRequestParser#parse(ByteBuffer, AjpRequestParseState, HttpServerExchange)}.
 *
 * <p>The tests build raw AJP forward-request packets and drive the parser through its public
 * {@code parse} entry point, asserting the resulting {@link HttpServerExchange} state and the
 * parser state machine transitions.</p>
 */
class AjpRequestParserParseTests {

    private static final String ENCODING = "UTF-8";

    // attribute codes as defined by the AJP protocol / AjpRequestParser.ATTRIBUTES
    private static final int CONTEXT_CODE = 0x01;
    private static final int REMOTE_USER_CODE = 0x03;
    private static final int AUTH_TYPE_CODE = 0x04;
    private static final int QUERY_STRING_CODE = 0x05;
    private static final int SSL_CERT_CODE = 0x07;
    private static final int SSL_CIPHER_CODE = 0x08;
    private static final int SSL_SESSION_CODE = 0x09;
    private static final int REQ_ATTRIBUTE_CODE = 0x0A;
    private static final int SSL_KEY_SIZE_CODE = 0x0B;
    private static final int SECRET_CODE = 0x0C;
    private static final int STORED_METHOD_CODE = 0x0D;

    private static final int HOST_HEADER_CODE = 0xA00B;
    private static final int CONTENT_TYPE_HEADER_CODE = 0xA007;
    private static final int USER_AGENT_HEADER_CODE = 0xA00E;

    private static AjpRequestParser defaultParser() {
        return new AjpRequestParser(ENCODING, true, 1000, 100, true, false);
    }

    private static AjpRequestParser parser(boolean doDecode, boolean slashDecodingFlag, boolean allowUnescaped,
                                           int maxParameters, int maxHeaders, String attributePattern, String secret) {
        return new AjpRequestParser(ENCODING, doDecode, maxParameters, maxHeaders, slashDecodingFlag,
                allowUnescaped, attributePattern, secret);
    }

    private static HttpServerExchange exchange() {
        return new HttpServerExchange(null);
    }

    private static void parse(AjpRequestParser parser, byte[] request, AjpRequestParseState state, HttpServerExchange exchange)
            throws Exception {
        parser.parse(ByteBuffer.wrap(request), state, exchange);
    }

    // ---------------------------------------------------------------------------------------------
    // normal / complete request parsing
    // ---------------------------------------------------------------------------------------------

    @Test
    void parseEmptyBufferDoesNothing() throws Exception {
        AjpRequestParser parser = defaultParser();
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();

        ByteBuffer buf = ByteBuffer.allocate(0);
        parser.parse(buf, state, exchange);

        assertEquals(AjpRequestParseState.BEGIN, state.state);
        assertFalse(state.isComplete());
        assertEquals(HttpString.EMPTY, exchange.getRequestMethod());
        assertNull(exchange.getRequestURI());
        assertNull(exchange.getProtocol());
        assertNull(exchange.getRequestScheme());
        assertEquals(0, exchange.getRequestHeaders().size());
        assertEquals(0, buf.position());
    }

    @Test
    void parseFullRequestPopulatesExchangeAndState() throws Exception {
        byte[] request = new Request()
                .dataSize(42)
                .codedHeader(HOST_HEADER_CODE, "example.com")
                .codedHeader(CONTENT_TYPE_HEADER_CODE, "text/plain")
                .codedHeader(USER_AGENT_HEADER_CODE, "test-agent")
                .namedHeader("X-Custom", "custom-value")
                .attribute(QUERY_STRING_CODE, "a=1&b=2")
                .build();

        AjpRequestParser parser = defaultParser();
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        ByteBuffer buf = ByteBuffer.wrap(request);

        parser.parse(buf, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(AjpRequestParseState.DONE, state.state);
        assertEquals(42, state.dataSize);
        assertEquals((byte) 2, state.prefix);
        assertEquals(4, state.numHeaders);
        assertFalse(state.badRequest);

        assertEquals(Methods.GET, exchange.getRequestMethod());
        assertEquals(new HttpString("HTTP/1.1"), exchange.getProtocol());
        assertEquals("http", exchange.getRequestScheme());
        assertEquals("/test", exchange.getRequestURI());
        assertEquals("/test", exchange.getRequestPath());
        assertEquals("/test", exchange.getRelativePath());

        assertEquals("127.0.0.1", state.remoteAddress);
        assertEquals("server.example.com", state.serverAddress);
        assertEquals(8080, state.serverPort);

        assertEquals("example.com", exchange.getRequestHeaders().getFirst(Headers.HOST));
        assertEquals("text/plain", exchange.getRequestHeaders().getFirst(Headers.CONTENT_TYPE));
        assertEquals("custom-value", exchange.getRequestHeaders().getFirst("X-Custom"));
        assertEquals("test-agent", exchange.getRequestHeaders().getFirst(Headers.USER_AGENT));

        assertEquals("a=1&b=2", exchange.getQueryString());
        assertEquals("1", exchange.getQueryParameters().get("a").getFirst());
        assertEquals("2", exchange.getQueryParameters().get("b").getFirst());

        assertEquals(buf.limit(), buf.position(), "the whole packet should have been consumed");
    }

    @Test
    void parseSslRequestSetsHttpsScheme() throws Exception {
        AjpRequestParser parser = defaultParser();

        AjpRequestParseState sslState = new AjpRequestParseState();
        HttpServerExchange sslExchange = exchange();
        parse(parser, new Request().ssl(1).build(), sslState, sslExchange);
        assertTrue(sslState.isComplete());
        assertEquals("https", sslExchange.getRequestScheme());

        AjpRequestParseState plainState = new AjpRequestParseState();
        HttpServerExchange plainExchange = exchange();
        parse(parser, new Request().ssl(0).build(), plainState, plainExchange);
        assertTrue(plainState.isComplete());
        assertEquals("http", plainExchange.getRequestScheme());
    }

    @Test
    void parseNonForwardRequestPrefixMarksDoneWithoutConsumingRemainder() throws Exception {
        byte[] request = new Request().prefix(AjpRequestParser.CPING).build();

        AjpRequestParser parser = defaultParser();
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        ByteBuffer buf = ByteBuffer.wrap(request);

        parser.parse(buf, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(AjpRequestParser.CPING, state.prefix);
        assertEquals(5, buf.position(), "only magic number, data size and prefix code are consumed");
        assertTrue(buf.hasRemaining());
        assertEquals(HttpString.EMPTY, exchange.getRequestMethod());
        assertNull(exchange.getRequestURI());
    }

    @Test
    void parseAfterDoneIsANoOp() throws Exception {
        byte[] request = new Request().build();

        AjpRequestParser parser = defaultParser();
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser, request, state, exchange);
        assertTrue(state.isComplete());

        ByteBuffer more = ByteBuffer.wrap(new byte[] {0x12, 0x34, 0x00, 0x05});
        parser.parse(more, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(0, more.position());
        assertEquals(Methods.GET, exchange.getRequestMethod());
        assertEquals("/test", exchange.getRequestURI());
    }

    // ---------------------------------------------------------------------------------------------
    // incremental / partial reads
    // ---------------------------------------------------------------------------------------------

    @Test
    void parseAcceptsInputSplitAtEveryBoundary() throws Exception {
        byte[] request = new Request()
                .dataSize(7)
                .codedHeader(HOST_HEADER_CODE, "example.com")
                .namedHeader("X-Custom", "custom-value")
                .attribute(QUERY_STRING_CODE, "a=1&b=2")
                .build();

        for (int split = 1; split < request.length; split++) {
            AjpRequestParseState state = new AjpRequestParseState();
            HttpServerExchange exchange = exchange();
            AjpRequestParser parser = defaultParser();

            parser.parse(ByteBuffer.wrap(request, 0, split), state, exchange);
            assertFalse(state.isComplete(), "request must not be complete after " + split + " of " + request.length + " bytes");

            parser.parse(ByteBuffer.wrap(request, split, request.length - split), state, exchange);
            assertTrue(state.isComplete(), "request must be complete after feeding the remainder at split " + split);
            assertEquals(Methods.GET, exchange.getRequestMethod(), "method for split " + split);
            assertEquals("/test", exchange.getRequestURI(), "uri for split " + split);
            assertEquals("/test", exchange.getRequestPath(), "path for split " + split);
            assertEquals("127.0.0.1", state.remoteAddress, "remote address for split " + split);
            assertEquals("example.com", exchange.getRequestHeaders().getFirst(Headers.HOST), "host header for split " + split);
            assertEquals("custom-value", exchange.getRequestHeaders().getFirst("X-Custom"), "custom header for split " + split);
            assertEquals("1", exchange.getQueryParameters().get("a").getFirst(), "query parameter for split " + split);
            assertEquals("2", exchange.getQueryParameters().get("b").getFirst(), "query parameter for split " + split);
        }
    }

    @Test
    void parsePartialBufferLeavesStateForResumption() throws Exception {
        byte[] request = new Request()
                .codedHeader(HOST_HEADER_CODE, "example.com")
                .attribute(QUERY_STRING_CODE, "q=v")
                .build();

        AjpRequestParser parser = defaultParser();
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();

        // magic number only: the parser must wait for the data size
        parser.parse(ByteBuffer.wrap(request, 0, 2), state, exchange);
        assertEquals(AjpRequestParseState.READING_DATA_SIZE, state.state);
        assertFalse(state.isComplete());

        // feed everything but the final attribute terminator
        parser.parse(ByteBuffer.wrap(request, 2, request.length - 3), state, exchange);
        assertEquals(AjpRequestParseState.READING_ATTRIBUTES, state.state);
        assertFalse(state.isComplete());
        assertEquals("example.com", exchange.getRequestHeaders().getFirst(Headers.HOST));

        // terminate the attribute block
        parser.parse(ByteBuffer.wrap(new byte[] {(byte) 0xFF}), state, exchange);
        assertTrue(state.isComplete());
        assertEquals("q=v", exchange.getQueryString());
    }

    // ---------------------------------------------------------------------------------------------
    // error paths
    // ---------------------------------------------------------------------------------------------

    @Test
    void parseWrongMagicNumberThrowsBadRequest() {
        byte[] request = new Request().magic(0x1235).build();

        AjpRequestParser parser = defaultParser();
        BadRequestException exception = assertThrows(BadRequestException.class,
                () -> parse(parser, request, new AjpRequestParseState(), exchange()));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("magic"),
                "unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains("4661"),
                "message should mention the offending value: " + exception.getMessage());
    }

    @Test
    void parseUnknownMethodCodeThrowsBadRequest() {
        byte[] request = new Request().method(30).build();

        AjpRequestParser parser = defaultParser();
        BadRequestException exception = assertThrows(BadRequestException.class,
                () -> parse(parser, request, new AjpRequestParseState(), exchange()));

        assertEquals("Unknown method type 30", exception.getMessage());
    }

    @Test
    void parseReservedMethodCodeIsIgnored() throws Exception {
        byte[] request = new Request().method(0xFF).build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(HttpString.EMPTY, exchange.getRequestMethod());
        assertEquals("", exchange.getQueryString());
    }

    @Test
    void parseTooManyHeadersMarksBadRequestAndIgnoresHeaders() throws Exception {
        byte[] request = new Request()
                .codedHeader(HOST_HEADER_CODE, "example.com")
                .namedHeader("X-Custom", "custom-value")
                .build();

        AjpRequestParser parser = parser(true, true, false, 1000, 1, null, null);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();

        parse(parser, request, state, exchange);

        assertTrue(state.isComplete());
        assertTrue(state.badRequest);
        assertEquals(2, state.numHeaders);
        assertEquals(0, exchange.getRequestHeaders().size());
    }

    @Test
    void parseNonAsciiRequestUriIsRejectedWhenUnescapedCharactersAreNotAllowed() {
        byte[] uri = new byte[] {'/', 'f', 'o', 'o', (byte) 0xC3, (byte) 0xA9};
        byte[] request = new Request().rawUri(uri).build();

        AjpRequestParser parser = parser(true, true, false, 1000, 100, null, null);
        assertThrows(BadRequestException.class,
                () -> parse(parser, request, new AjpRequestParseState(), exchange()));
    }

    @Test
    void parseNonAsciiQueryStringIsRejectedWhenUnescapedCharactersAreNotAllowed() {
        byte[] value = new byte[] {'a', '=', (byte) 0xC3, (byte) 0xA9};
        byte[] request = new Request().rawAttribute(QUERY_STRING_CODE, value).build();

        AjpRequestParser parser = parser(true, true, false, 1000, 100, null, null);
        assertThrows(BadRequestException.class,
                () -> parse(parser, request, new AjpRequestParseState(), exchange()));
    }

    @Test
    void parseInvalidHeaderNameIsRejected() {
        byte[] request = new Request().namedHeader("bad header", "value").build();

        assertThrows(IllegalArgumentException.class,
                () -> parse(defaultParser(), request, new AjpRequestParseState(), exchange()));
    }

    // ---------------------------------------------------------------------------------------------
    // request URI handling
    // ---------------------------------------------------------------------------------------------

    @Test
    void parsePercentEncodedRequestUriDecodesPathButKeepsOriginalUri() throws Exception {
        byte[] request = new Request().uri("/foo%20bar%2Fbaz").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(true, true, false, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("/foo%20bar%2Fbaz", exchange.getRequestURI());
        assertEquals("/foo bar/baz", exchange.getRequestPath());
        assertEquals("/foo bar/baz", exchange.getRelativePath());
    }

    @Test
    void parseEncodedRequestUriKeepsEncodingWhenDecodingIsDisabled() throws Exception {
        byte[] request = new Request().uri("/foo%20bar").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(false, true, false, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("/foo%20bar", exchange.getRequestURI());
        assertEquals("/foo%20bar", exchange.getRequestPath());
        assertEquals("/foo%20bar", exchange.getRelativePath());
    }

    @Test
    void parseEncodedSlashIsPreservedWhenSlashDecodingIsDisabled() throws Exception {
        byte[] request = new Request().uri("/foo%2Fbar%20baz").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(true, false, false, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("/foo%2Fbar baz", exchange.getRequestPath());
        assertEquals("/foo%2Fbar baz", exchange.getRelativePath());
    }

    @Test
    void parseUnescapedRequestUriIsDecodedWhenAllowed() throws Exception {
        byte[] uri = new byte[] {'/', 'f', 'o', 'o', (byte) 0xC3, (byte) 0xA9};
        byte[] request = new Request().rawUri(uri).build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(true, true, true, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("/foo\u00e9", exchange.getRequestURI());
        assertEquals("/foo\u00e9", exchange.getRequestPath());
        assertEquals("/foo\u00e9", exchange.getRelativePath());
    }

    @Test
    void parseRequestUriWithPathParameterExtractsParameter() throws Exception {
        byte[] request = new Request().uri("/foo;jsessionid=abc123").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("/foo;jsessionid=abc123", exchange.getRequestURI());
        assertEquals("/foo", exchange.getRequestPath());
        assertEquals("/foo", exchange.getRelativePath());
        assertEquals("abc123", exchange.getPathParameters().get("jsessionid").getFirst());
    }

    // ---------------------------------------------------------------------------------------------
    // query string attributes
    // ---------------------------------------------------------------------------------------------

    @Test
    void parseQueryStringAttributeDecodesValues() throws Exception {
        byte[] request = new Request().attribute(QUERY_STRING_CODE, "a=1%202&b=%C3%A9").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("a=1%202&b=%C3%A9", exchange.getQueryString());
        assertEquals("a=1%202&b=%C3%A9", exchange.getDecodedQueryString());
        assertEquals("1 2", exchange.getQueryParameters().get("a").getFirst());
        assertEquals("\u00e9", exchange.getQueryParameters().get("b").getFirst());
    }

    @Test
    void parseUnescapedQueryStringAttributeIsDecodedWhenAllowed() throws Exception {
        byte[] value = new byte[] {'a', '=', (byte) 0xC3, (byte) 0xA9};
        byte[] request = new Request().rawAttribute(QUERY_STRING_CODE, value).build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(true, true, true, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("\u00e9", exchange.getDecodedQueryString().substring(2));
        assertEquals("\u00e9", exchange.getQueryParameters().get("a").getFirst());
    }

    @Test
    void parseQueryStringOverParameterLimitMarksBadRequest() throws Exception {
        byte[] request = new Request().attribute(QUERY_STRING_CODE, "a=1&b=2&c=3").build();

        AjpRequestParser parser = parser(true, true, false, 1, 100, null, null);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();

        parse(parser, request, state, exchange);

        assertTrue(state.isComplete());
        assertTrue(state.badRequest);
        assertEquals("a=1&b=2&c=3", exchange.getQueryString());
    }

    // ---------------------------------------------------------------------------------------------
    // attributes
    // ---------------------------------------------------------------------------------------------

    @Test
    void parseRemoteUserAndAuthTypeAttributes() throws Exception {
        byte[] request = new Request()
                .attribute(REMOTE_USER_CODE, "alice")
                .attribute(AUTH_TYPE_CODE, "BASIC")
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("alice", exchange.getAttachment(ExternalAuthenticationMechanism.EXTERNAL_PRINCIPAL));
        assertEquals("alice", exchange.getAttachment(HttpServerExchange.REMOTE_USER));
        assertEquals("BASIC", exchange.getAttachment(ExternalAuthenticationMechanism.EXTERNAL_AUTHENTICATION_TYPE));
    }

    @Test
    void parseStoredMethodAttributeOverridesRequestMethod() throws Exception {
        byte[] request = new Request()
                .attribute(STORED_METHOD_CODE, "PATCH")
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(Methods.PATCH, exchange.getRequestMethod());
    }

    @Test
    void parseSslAttributesPopulateState() throws Exception {
        byte[] request = new Request()
                .attribute(SSL_CERT_CODE, "cert-data")
                .attribute(SSL_CIPHER_CODE, "TLS_AES_256_GCM_SHA384")
                .attribute(SSL_SESSION_CODE, "session-id")
                .intAttribute(SSL_KEY_SIZE_CODE, 256)
                .namedAttribute(AjpRequestParser.AJP_SSL_PROTOCOL, "TLSv1.3")
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("cert-data", state.sslCert);
        assertEquals("TLS_AES_256_GCM_SHA384", state.sslCipher);
        assertEquals("session-id", state.sslSessionId);
        assertEquals("256", state.sslKeySize);
        assertEquals("TLSv1.3", state.secureProtocol);
    }

    @Test
    void parseAjpRemotePortAttributeSetsRemotePort() throws Exception {
        byte[] request = new Request()
                .namedAttribute(AjpRequestParser.AJP_REMOTE_PORT, "4567")
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals(4567, state.remotePort);
    }

    @Test
    void parseSecretAttributeOnlySucceedsWithMatchingConfiguredSecret() throws Exception {
        byte[] request = new Request().attribute(SECRET_CODE, "s3cret").build();

        AjpRequestParseState matchingState = new AjpRequestParseState();
        parse(parser(true, true, false, 1000, 100, null, "s3cret"), request, matchingState, exchange());
        assertTrue(matchingState.isComplete());
        assertTrue(matchingState.secretProvided);

        AjpRequestParseState wrongState = new AjpRequestParseState();
        parse(parser(true, true, false, 1000, 100, null, "other"), request, wrongState, exchange());
        assertTrue(wrongState.isComplete());
        assertFalse(wrongState.secretProvided);

        AjpRequestParseState unconfiguredState = new AjpRequestParseState();
        parse(parser(true, true, false, 1000, 100, null, null), request, unconfiguredState, exchange());
        assertTrue(unconfiguredState.isComplete());
        assertFalse(unconfiguredState.secretProvided);
    }

    @Test
    void parseKnownAttributeIsStoredInStateAttributes() throws Exception {
        byte[] request = new Request().attribute(CONTEXT_CODE, "/my-context").build();

        AjpRequestParseState state = new AjpRequestParseState();
        parse(defaultParser(), request, state, exchange());

        assertTrue(state.isComplete());
        assertNotNull(state.attributes);
        assertEquals("/my-context", state.attributes.get(AjpRequestParser.CONTEXT));
        assertEquals(1, state.attributes.size());
    }

    @Test
    void parseCustomAttributesAreFilteredByConfiguredPattern() throws Exception {
        byte[] request = new Request()
                .namedAttribute("custom.one", "first")
                .namedAttribute("custom.two", "second")
                .namedAttribute("forbidden.attr", "nope")
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        parse(parser(true, true, false, 1000, 100, "custom\\..*", null), request, state, exchange());

        assertTrue(state.isComplete());
        assertNotNull(state.attributes);
        assertEquals(2, state.attributes.size());
        assertEquals("first", state.attributes.get("custom.one"));
        assertEquals("second", state.attributes.get("custom.two"));
        assertFalse(state.attributes.containsKey("forbidden.attr"));
    }

    @Test
    void parseUnknownAttributeCodesAreIgnored() throws Exception {
        byte[] request = new Request()
                .rawAttribute(0x00)
                .rawAttribute(0x0E)
                .rawAttribute(0xC8)
                .build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertNull(state.attributes);
        assertEquals("/test", exchange.getRequestURI());
    }

    @Test
    void parseRequestUriPathParameterLimitMarksBadRequest() throws Exception {
        byte[] request = new Request().uri("/foo;a=1;b=2").build();

        AjpRequestParser parser = parser(true, true, false, 1, 100, null, null);
        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();

        parse(parser, request, state, exchange);

        assertTrue(state.isComplete());
        assertTrue(state.badRequest);
        assertEquals("/foo;a=1;b=2", exchange.getRequestURI());
    }

    @Test
    void parseEncodedPathParameterIsDecodedWhenUriContainsEncodedCharacters() throws Exception {
        byte[] request = new Request().uri("/foo;jsessionid=a%20b").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(defaultParser(), request, state, exchange);

        assertTrue(state.isComplete());
        assertFalse(state.badRequest);
        assertEquals("/foo", exchange.getRequestPath());
        assertEquals("a b", exchange.getPathParameters().get("jsessionid").getFirst());
    }

    @Test
    void parseQueryStringAttributeKeepsEncodingWhenDecodingIsDisabled() throws Exception {
        byte[] request = new Request().attribute(QUERY_STRING_CODE, "a=1%202").build();

        AjpRequestParseState state = new AjpRequestParseState();
        HttpServerExchange exchange = exchange();
        parse(parser(false, true, false, 1000, 100, null, null), request, state, exchange);

        assertTrue(state.isComplete());
        assertEquals("a=1%202", exchange.getQueryString());
        assertEquals("1%202", exchange.getQueryParameters().get("a").getFirst());
    }

    // ---------------------------------------------------------------------------------------------
    // raw AJP packet builder
    // ---------------------------------------------------------------------------------------------

    private static final class Request {

        private final ByteArrayOutputStream headers = new ByteArrayOutputStream();
        private final ByteArrayOutputStream attributes = new ByteArrayOutputStream();

        private int magic = 0x1234;
        private int dataSize = 0;
        private int prefix = AjpRequestParser.FORWARD_REQUEST;
        private int method = 2; // GET
        private String protocol = "HTTP/1.1";
        private String uri = "/test";
        private byte[] uriOverride;
        private String remoteAddr = "127.0.0.1";
        private String remoteHost = "localhost";
        private String serverName = "server.example.com";
        private int serverPort = 8080;
        private int ssl = 0;
        private int headerCount;
        private boolean attributeTerminator = true;

        Request magic(int magic) {
            this.magic = magic;
            return this;
        }

        Request dataSize(int dataSize) {
            this.dataSize = dataSize;
            return this;
        }

        Request prefix(int prefix) {
            this.prefix = prefix;
            return this;
        }

        Request method(int method) {
            this.method = method;
            return this;
        }

        Request uri(String uri) {
            this.uri = uri;
            this.uriOverride = null;
            return this;
        }

        Request rawUri(byte[] uri) {
            this.uriOverride = uri;
            return this;
        }

        Request serverName(String serverName) {
            this.serverName = serverName;
            return this;
        }

        Request serverPort(int serverPort) {
            this.serverPort = serverPort;
            return this;
        }

        Request ssl(int ssl) {
            this.ssl = ssl;
            return this;
        }

        Request namedHeader(String name, String value) {
            writeString(headers, name.getBytes(StandardCharsets.ISO_8859_1));
            writeString(headers, value.getBytes(StandardCharsets.ISO_8859_1));
            headerCount++;
            return this;
        }

        Request codedHeader(int code, String value) {
            writeShort(headers, code);
            writeString(headers, value.getBytes(StandardCharsets.ISO_8859_1));
            headerCount++;
            return this;
        }

        Request attribute(int code, String value) {
            return attribute(code, value.getBytes(StandardCharsets.ISO_8859_1));
        }

        Request attribute(int code, byte[] value) {
            attributes.write(code);
            writeString(attributes, value);
            return this;
        }

        Request rawAttribute(int code) {
            attributes.write(code);
            return this;
        }

        Request rawAttribute(int code, byte[] value) {
            return attribute(code, value);
        }

        Request intAttribute(int code, int value) {
            attributes.write(code);
            writeShort(attributes, value);
            return this;
        }

        Request namedAttribute(String name, String value) {
            attributes.write(REQ_ATTRIBUTE_CODE);
            writeString(attributes, name.getBytes(StandardCharsets.ISO_8859_1));
            writeString(attributes, value.getBytes(StandardCharsets.ISO_8859_1));
            return this;
        }

        Request omitAttributeTerminator() {
            this.attributeTerminator = false;
            return this;
        }

        byte[] build() {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            writeShort(out, magic);
            writeShort(out, dataSize);
            out.write(prefix);
            out.write(method);
            writeString(out, protocol.getBytes(StandardCharsets.ISO_8859_1));
            if (uriOverride != null) {
                writeString(out, uriOverride);
            } else {
                writeString(out, uri.getBytes(StandardCharsets.ISO_8859_1));
            }
            writeString(out, remoteAddr.getBytes(StandardCharsets.ISO_8859_1));
            writeString(out, remoteHost.getBytes(StandardCharsets.ISO_8859_1));
            writeString(out, serverName.getBytes(StandardCharsets.ISO_8859_1));
            writeShort(out, serverPort);
            out.write(ssl);
            writeShort(out, headerCount);
            writeTo(out, headers);
            writeTo(out, attributes);
            if (attributeTerminator) {
                out.write(0xFF);
            }
            return out.toByteArray();
        }

        private static void writeTo(ByteArrayOutputStream target, ByteArrayOutputStream source) {
            byte[] bytes = source.toByteArray();
            target.write(bytes, 0, bytes.length);
        }

        private static void writeShort(ByteArrayOutputStream out, int value) {
            out.write((value >> 8) & 0xFF);
            out.write(value & 0xFF);
        }

        private static void writeString(ByteArrayOutputStream out, byte[] value) {
            writeShort(out, value.length);
            out.write(value, 0, value.length);
            out.write(0); // null terminator
        }
    }
}
