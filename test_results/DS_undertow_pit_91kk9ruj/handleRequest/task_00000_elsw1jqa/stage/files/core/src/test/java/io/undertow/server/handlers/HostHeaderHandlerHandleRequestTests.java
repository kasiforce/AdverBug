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
package io.undertow.server.handlers;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.net.SocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Stream;

import io.undertow.connector.ByteBufferPool;
import io.undertow.server.HttpHandler;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.HttpUpgradeListener;
import io.undertow.server.SSLSessionInfo;
import io.undertow.server.ServerConnection;
import io.undertow.util.Headers;
import io.undertow.util.HttpString;
import io.undertow.util.Protocols;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import org.xnio.ChannelListener;
import org.xnio.Option;
import org.xnio.OptionMap;
import org.xnio.Pool;
import org.xnio.StreamConnection;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.Configurable;
import org.xnio.channels.ConnectedChannel;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.conduits.ConduitStreamSinkChannel;
import org.xnio.conduits.ConduitStreamSourceChannel;
import org.xnio.conduits.ReadReadyHandler;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.StreamSourceConduit;

/**
 * Tests for the request handling behaviour of {@link HostHeaderHandler}.
 */
class HostHeaderHandlerHandleRequestTests {

    private static final HttpString HTTP_1_1 = Protocols.HTTP_1_1;

    @ParameterizedTest(name = "valid Host header [{0}] is accepted")
    @MethodSource("validHostHeaders")
    void validHostHeadersAreAccepted(String host) throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, host);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @ParameterizedTest(name = "invalid Host header [{0}] is rejected with [{1}]")
    @MethodSource("invalidHostHeaders")
    void invalidHostHeadersAreRejected(String host, String expectedReason) throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, host);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, expectedReason, nextCalls);
    }

    @Test
    void missingHostHeaderIsRejectedForHttp11() throws Exception {
        final HttpServerExchange exchange = newExchange(HTTP_1_1);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, HostHeaderHandler.STATUS_NO_HOST_HEADER, nextCalls);
    }

    @Test
    void multipleHostHeadersAreRejected() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "example.com", "other.example.com");
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, HostHeaderHandler.STATUS_TOO_MANY_HOST_HEADERS, nextCalls);
    }

    @Test
    void missingHostHeaderIsAllowedForHttp10() throws Exception {
        final HttpServerExchange exchange = newExchange(Protocols.HTTP_1_0);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @Test
    void missingHostHeaderIsAllowedForHttp09() throws Exception {
        final HttpServerExchange exchange = newExchange(Protocols.HTTP_0_9);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @Test
    void validHostHeaderIsCheckedForHttp10() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(Protocols.HTTP_1_0, "[::1]:8080");
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @Test
    void malformedHostHeaderIsRejectedForHttp10() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(Protocols.HTTP_1_0, "example.com:not-a-port");
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, HostHeaderHandler.STATUS_MALFORMED_PORT, nextCalls);
    }

    @Test
    void hostMatchingHostIncludedInRequestUriIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "example.com");
        exchange.setRequestURI("http://example.com/some/path", true);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @Test
    void hostWithPortMatchingHostIncludedInRequestUriIsAccepted() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "example.com:8080");
        exchange.setRequestURI("http://example.com:8080/some/path", true);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    @Test
    void hostNotMatchingHostIncludedInRequestUriIsRejected() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "example.com");
        exchange.setRequestURI("http://other.test/some/path", true);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, HostHeaderHandler.STATUS_HOST_NO_MATCH, nextCalls);
    }

    @Test
    void emptyHostWithHostIncludedInRequestUriIsRejected() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "");
        exchange.setRequestURI("http://example.com/some/path", true);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertRejected(exchange, HostHeaderHandler.STATUS_HOST_NO_MATCH, nextCalls);
    }

    @Test
    void hostIsNotComparedToRequestUriForOriginFormRequests() throws Exception {
        final HttpServerExchange exchange = exchangeWithHosts(HTTP_1_1, "example.com");
        exchange.setRequestURI("/some/path", false);
        final AtomicInteger nextCalls = new AtomicInteger();

        new HostHeaderHandler(countingHandler(nextCalls)).handleRequest(exchange);

        assertForwarded(exchange, nextCalls);
    }

    static Stream<String> validHostHeaders() {
        return Stream.of(
                "example.com",
                "localhost",
                "sub-domain.example",
                "exa%20mple.com",
                "192.168.1.1",
                "192.168.1.1:80",
                "example.com:8080",
                "example.com:65535",
                "[::1]",
                "[2001:db8::1]",
                "[::1]:8080",
                "[v1.a]",
                "[vF.foo:bar]",
                "355.0.0.0",
                "a_b~!$&'()*+,;="
        );
    }

    static Stream<Arguments> invalidHostHeaders() {
        return Stream.of(
                Arguments.of("example.com:abc", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("example.com:", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("example.com:0", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("example.com:-1", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("example.com:65536", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("[::1]:0", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("[::1]:abc", HostHeaderHandler.STATUS_MALFORMED_PORT),
                Arguments.of("[::1", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("[zz]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("abc]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("foo]:80", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("[v.a]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("[v1.]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("[::1]abc:80", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("[vG.a]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("[v1.a b]", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("exa mple.com", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("user@example.com", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("example.com:80:90", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("exa%2Gmple.com", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL_BAD_CHARS),
                Arguments.of("abc%2", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL),
                Arguments.of("abc%", HostHeaderHandler.STATUS_MALFORMED_IP_LITERAL)
        );
    }

    private static HttpServerExchange newExchange(HttpString protocol) {
        return new HttpServerExchange(new FakeServerConnection()).setProtocol(protocol);
    }

    private static HttpServerExchange exchangeWithHosts(HttpString protocol, String... hosts) {
        final HttpServerExchange exchange = newExchange(protocol);
        for (String host : hosts) {
            exchange.getRequestHeaders().add(Headers.HOST, host);
        }
        return exchange;
    }

    private static HttpHandler countingHandler(AtomicInteger nextCalls) {
        return exchange -> nextCalls.incrementAndGet();
    }

    private static void assertForwarded(HttpServerExchange exchange, AtomicInteger nextCalls) {
        assertEquals(1, nextCalls.get(), "the next handler should have been invoked exactly once");
        assertEquals(200, exchange.getStatusCode(), "a forwarded exchange must not be marked as an error");
        assertNull(exchange.getReasonPhrase(), "a forwarded exchange must not have an error reason phrase");
        assertFalse(exchange.isComplete(), "a forwarded exchange must not be terminated by this handler");
        assertNull(exchange.getResponseHeaders().getFirst(Headers.CONTENT_LENGTH));
        assertNull(exchange.getResponseHeaders().getFirst(Headers.CONNECTION));
    }

    private static void assertRejected(HttpServerExchange exchange, String expectedReason, AtomicInteger nextCalls) {
        assertEquals(0, nextCalls.get(), "the next handler must not be invoked for a rejected request");
        assertEquals(400, exchange.getStatusCode(), "rejected requests should produce a 400 response");
        assertEquals(expectedReason, exchange.getReasonPhrase(), "unexpected rejection reason");
        assertEquals("0", exchange.getResponseHeaders().getFirst(Headers.CONTENT_LENGTH));
        assertEquals("close", exchange.getResponseHeaders().getFirst(Headers.CONNECTION));
        assertTrue(exchange.isComplete(), "the exchange should be ended after an error response");
    }

    /**
     * A minimal connection implementation. It is reported as closed so that
     * {@link HttpServerExchange#endExchange()} can finish without needing real channels.
     */
    private static final class FakeServerConnection extends ServerConnection {

        @Override
        public Pool<ByteBuffer> getBufferPool() {
            return null;
        }

        @Override
        public ByteBufferPool getByteBufferPool() {
            return null;
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }

        @Override
        public XnioIoThread getIoThread() {
            return null;
        }

        @Override
        public HttpServerExchange sendOutOfBandResponse(HttpServerExchange exchange) {
            return exchange;
        }

        @Override
        public boolean isContinueResponseSupported() {
            return false;
        }

        @Override
        public void terminateRequestChannel(HttpServerExchange exchange) {
        }

        @Override
        public boolean isOpen() {
            return false;
        }

        @Override
        public boolean supportsOption(Option<?> option) {
            return false;
        }

        @Override
        public <T> T getOption(Option<T> option) {
            return null;
        }

        @Override
        public <T> T setOption(Option<T> option, T value) {
            return null;
        }

        @Override
        public void close() throws IOException {
        }

        @Override
        public ChannelListener.Setter<? extends ConnectedChannel> getCloseSetter() {
            return null;
        }

        @Override
        public SocketAddress getPeerAddress() {
            return null;
        }

        @Override
        public <A extends SocketAddress> A getPeerAddress(Class<A> type) {
            return null;
        }

        @Override
        public SocketAddress getLocalAddress() {
            return null;
        }

        @Override
        public <A extends SocketAddress> A getLocalAddress(Class<A> type) {
            return null;
        }

        @Override
        public OptionMap getUndertowOptions() {
            return OptionMap.EMPTY;
        }

        @Override
        public int getBufferSize() {
            return 0;
        }

        @Override
        public SSLSessionInfo getSslSessionInfo() {
            return null;
        }

        @Override
        public void setSslSessionInfo(SSLSessionInfo sessionInfo) {
        }

        @Override
        public void addCloseListener(CloseListener listener) {
        }

        @Override
        protected StreamConnection upgradeChannel() {
            return null;
        }

        @Override
        protected ConduitStreamSinkChannel getSinkChannel() {
            return null;
        }

        @Override
        protected ConduitStreamSourceChannel getSourceChannel() {
            return new ConduitStreamSourceChannel(Configurable.EMPTY, new EmptySourceConduit());
        }

        @Override
        protected StreamSinkConduit getSinkConduit(HttpServerExchange exchange, StreamSinkConduit conduit) {
            return conduit;
        }

        @Override
        protected boolean isUpgradeSupported() {
            return false;
        }

        @Override
        protected boolean isConnectSupported() {
            return false;
        }

        @Override
        protected void exchangeComplete(HttpServerExchange exchange) {
        }

        @Override
        protected void setUpgradeListener(HttpUpgradeListener upgradeListener) {
        }

        @Override
        protected void setConnectListener(HttpUpgradeListener connectListener) {
        }

        @Override
        protected void maxEntitySizeUpdated(HttpServerExchange exchange) {
        }

        @Override
        public String getTransportProtocol() {
            return "http";
        }

        @Override
        public boolean isRequestTrailerFieldsSupported() {
            return false;
        }
    }

    private static final class EmptySourceConduit implements StreamSourceConduit {

        private boolean shutdown;
        private ReadReadyHandler readReadyHandler;

        @Override
        public long transferTo(long position, long count, FileChannel target) {
            return -1;
        }

        @Override
        public long transferTo(long count, ByteBuffer throughBuffer, StreamSinkChannel target) {
            return -1;
        }

        @Override
        public int read(ByteBuffer dst) {
            return -1;
        }

        @Override
        public long read(ByteBuffer[] dsts, int offs, int len) {
            return -1;
        }

        @Override
        public void terminateReads() {
            shutdown = true;
        }

        @Override
        public boolean isReadShutdown() {
            return shutdown;
        }

        @Override
        public void resumeReads() {
        }

        @Override
        public void suspendReads() {
        }

        @Override
        public void wakeupReads() {
        }

        @Override
        public boolean isReadResumed() {
            return false;
        }

        @Override
        public void awaitReadable() {
        }

        @Override
        public void awaitReadable(long time, TimeUnit timeUnit) {
        }

        @Override
        public XnioIoThread getReadThread() {
            return null;
        }

        @Override
        public void setReadReadyHandler(ReadReadyHandler handler) {
            this.readReadyHandler = handler;
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }
    }
}
