package io.undertow.server.protocol.ajp;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.SocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import io.undertow.UndertowOptions;
import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.ConnectorStatisticsImpl;
import io.undertow.server.HttpHandler;
import io.undertow.server.HttpServerExchange;
import io.undertow.util.HttpString;
import io.undertow.util.Methods;
import io.undertow.util.SameThreadExecutor;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.xnio.OptionMap;
import org.xnio.StreamConnection;
import org.xnio.Xnio;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.channels.StreamSourceChannel;
import org.xnio.conduits.ReadReadyHandler;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.StreamSourceConduit;
import org.xnio.conduits.WriteReadyHandler;

class AjpReadListenerHandleEventTests {

    private static final int BUFFER_SIZE = 8192;

    private static final byte[] BAD_REQUEST_RESPONSE = {
            'A', 'B', 0, 8, 4, 0x01, (byte) 0x90, 0, 0, 0, 0, 0,
            'A', 'B', 0, 2, 5, 0
    };

    private static final byte[] INTERNAL_SERVER_ERROR_RESPONSE = {
            'A', 'B', 0, 8, 4, 0x01, (byte) 0xF4, 0, 0, 0, 0, 0,
            'A', 'B', 0, 2, 5, 0
    };

    private static final byte[] CPONG = {'A', 'B', 0, 1, 9};

    private static XnioWorker worker;
    private static XnioIoThread ioThread;

    @BeforeAll
    static void createIoThread() throws IOException {
        worker = Xnio.getInstance().createWorker(OptionMap.EMPTY);
        ioThread = worker.getIoThread();
    }

    @AfterAll
    static void shutdownWorker() throws InterruptedException {
        if (worker != null) {
            worker.shutdown();
            worker.awaitTermination(5, TimeUnit.SECONDS);
        }
    }

    @Test
    void writeShutdownClosesConnectionAndSuspendsReadsWithoutAllocating() {
        Scenario scenario = newScenario(new byte[0], 0, OptionMap.EMPTY, "https", null, 100,
                null, false, true);

        scenario.handleEvent();

        assertFalse(scenario.connection.isOpen());
        assertEquals(0, scenario.bufferPool.allocations());
        assertEquals(0, scenario.source.readCalls);
        assertEquals(1, scenario.source.suspendCalls);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void readShutdownClosesConnectionAndSuspendsReadsWithoutAllocating() {
        Scenario scenario = newScenario(new byte[0], 0, OptionMap.EMPTY, "https", null, 100,
                null, true, false);

        scenario.handleEvent();

        assertFalse(scenario.connection.isOpen());
        assertEquals(0, scenario.bufferPool.allocations());
        assertEquals(0, scenario.source.readCalls);
        assertEquals(1, scenario.source.suspendCalls);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void zeroReadRegistersListenerResumesReadsAndReleasesBuffer() {
        Scenario scenario = newScenario(new byte[0], 0, OptionMap.EMPTY, "https", null, 100,
                null, false, false);

        scenario.handleEvent();

        assertEquals(1, scenario.source.readCalls);
        assertSame(scenario.listener, scenario.channel.getSourceChannel().getReadListener());
        assertTrue(scenario.source.readResumed);
        assertEquals(1, scenario.source.resumeCalls);
        assertTrue(scenario.connection.isOpen());
        assertEquals(1, scenario.bufferPool.allocations());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void incompleteRequestRearmsReadWhenNoMoreBytesAreAvailable() {
        Scenario scenario = newScenario(new byte[]{0x12, 0x34, 0x00}, 0, OptionMap.EMPTY, "https",
                null, 100, null, false, false);

        scenario.handleEvent();

        assertEquals(2, scenario.source.readCalls);
        assertSame(scenario.listener, scenario.channel.getSourceChannel().getReadListener());
        assertTrue(scenario.source.readResumed);
        assertTrue(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void endOfStreamShutsDownBothDirectionsAndClosesConnection() {
        Scenario scenario = newScenario(new byte[0], -1, OptionMap.EMPTY, "https", null, 100,
                null, false, false);

        scenario.handleEvent();

        assertTrue(scenario.source.readShutdown);
        assertTrue(scenario.sink.writeShutdown);
        assertTrue(scenario.source.terminateReadsCalls >= 1);
        assertTrue(scenario.sink.terminateWritesCalls >= 1);
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void malformedMagicWritesBadRequestAndClosesConnection() {
        Scenario scenario = newScenario(new byte[]{0x12, 0x35}, 0, OptionMap.EMPTY, "https", null,
                100, null, false, false);

        scenario.handleEvent();

        assertArrayEquals(BAD_REQUEST_RESPONSE, scenario.sink.writtenBytes());
        assertTrue(scenario.source.readShutdown);
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void ioFailureWhileReadingWritesInternalServerErrorAndClosesConnection() {
        Scenario scenario = newScenario(new byte[0], 0, OptionMap.EMPTY, "https", null, 100,
                null, false, false);
        scenario.source.readFailure = new IOException("simulated read failure");

        scenario.handleEvent();

        assertArrayEquals(INTERNAL_SERVER_ERROR_RESPONSE, scenario.sink.writtenBytes());
        assertTrue(scenario.source.readShutdown);
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void unexpectedParserFailureWritesInternalServerErrorAndClosesConnection() {
        AjpRequestParser failingParser = new AjpRequestParser("UTF-8", true, 100, 100,
                false, false) {
            @Override
            public void parse(ByteBuffer buf, AjpRequestParseState state, HttpServerExchange exchange) {
                throw new IllegalStateException("simulated parser failure");
            }
        };
        Scenario scenario = newScenario(new byte[]{0x12, 0x34}, 0, OptionMap.EMPTY, "https",
                null, 100, null, false, false, failingParser);

        scenario.handleEvent();

        assertArrayEquals(INTERNAL_SERVER_ERROR_RESPONSE, scenario.sink.writtenBytes());
        assertTrue(scenario.source.readShutdown);
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void cpongPrefixRearmsReadsWithoutClosingConnection() {
        Scenario scenario = newScenario(controlPacket(AjpRequestParser.CPONG), 0, OptionMap.EMPTY,
                "https", null, 100, null, false, false);

        scenario.handleEvent();

        assertSame(scenario.listener, scenario.channel.getSourceChannel().getReadListener());
        assertTrue(scenario.source.readResumed);
        assertTrue(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.sink.writeCalls);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void cpingPrefixWritesCpongAndRearmsReads() {
        Scenario scenario = newScenario(controlPacket(AjpRequestParser.CPING), 0, OptionMap.EMPTY,
                "https", null, 100, null, false, false);

        scenario.handleEvent();

        assertArrayEquals(CPONG, scenario.sink.writtenBytes());
        assertSame(scenario.listener, scenario.channel.getSourceChannel().getReadListener());
        assertTrue(scenario.source.readResumed);
        assertTrue(scenario.connection.isOpen());
        assertEquals(2, scenario.bufferPool.allocations());
        assertTrue(scenario.bufferPool.allBuffers().stream().allMatch(b -> b.closed));
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void unknownPrefixClosesConnectionWithoutInvokingHandler() {
        Scenario scenario = newScenario(controlPacket(AjpRequestParser.SHUTDOWN), 0, OptionMap.EMPTY,
                "https", null, 100, null, false, false);

        scenario.handleEvent();

        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void validForwardRequestInvokesHandlerWithParsedMetadata() {
        OptionMap options = OptionMap.create(UndertowOptions.RECORD_REQUEST_START_TIME, true);
        ConnectorStatisticsImpl statistics = new ConnectorStatisticsImpl();
        byte[] request = forwardRequest("/hello", "name=bob", null, "X-Test", "value");
        Scenario scenario = newScenario(request, 0, options, "https", null, 100, statistics,
                false, false);

        scenario.handleEvent();

        assertEquals(1, scenario.handlerCalls.get());
        HttpServerExchange exchange = scenario.exchange.get();
        assertNotNull(exchange);
        assertEquals(Methods.GET, exchange.getRequestMethod());
        assertEquals("/hello", exchange.getRequestURI());
        assertEquals("/hello", exchange.getRequestPath());
        assertEquals("name=bob", exchange.getQueryString());
        assertEquals("bob", exchange.getQueryParameters().get("name").getFirst());
        assertEquals("value", exchange.getRequestHeaders().getFirst(new HttpString("X-Test")));
        assertEquals("https", exchange.getRequestScheme());
        assertEquals(new InetSocketAddress("127.0.0.1", 0), exchange.getSourceAddress());
        assertEquals("localhost", exchange.getDestinationAddress().getHostString());
        assertEquals(8080, exchange.getDestinationAddress().getPort());
        assertTrue(exchange.isPersistent());
        assertTrue(exchange.getRequestStartTime() > 0);
        assertEquals(1, statistics.getRequestCount());
        assertEquals(1, statistics.getActiveRequests());
        assertEquals(1, statistics.getMaxActiveRequests());
        assertTrue(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
    }

    @Test
    void unconsumedBytesAfterCompletedRequestAreRetainedForTheNextRequest() {
        byte[] extra = controlPacket(AjpRequestParser.CPONG);
        byte[] request = concatenate(forwardRequest("/first", null, null), extra);
        Scenario scenario = newScenario(request, 0, OptionMap.EMPTY, "https", null, 100, null,
                false, false);

        scenario.handleEvent();

        assertEquals(1, scenario.handlerCalls.get());
        TrackingPooledByteBuffer retained = scenario.bufferPool.onlyBuffer();
        assertSame(retained, scenario.connection.getExtraBytes());
        assertFalse(retained.closed);
        ByteBuffer retainedBytes = retained.getBuffer();
        byte[] actual = new byte[retainedBytes.remaining()];
        retainedBytes.get(actual);
        assertArrayEquals(extra, actual);
        assertTrue(scenario.connection.isOpen());
    }

    @Test
    void existingExtraBytesAreParsedBeforeReadingFromTheChannel() {
        byte[] request = forwardRequest("/from-extra", null, null);
        Scenario scenario = newScenario(new byte[0], 0, OptionMap.EMPTY, "https", null, 100,
                null, false, false);
        TrackingPooledByteBuffer extra = new TrackingPooledByteBuffer(ByteBuffer.wrap(request));
        scenario.connection.setExtraBytes(extra);

        scenario.handleEvent();

        assertEquals(1, scenario.handlerCalls.get());
        assertEquals(0, scenario.source.readCalls);
        assertEquals(0, scenario.bufferPool.allocations());
        assertTrue(extra.closed);
        assertEquals("/from-extra", scenario.exchange.get().getRequestURI());
        assertTrue(scenario.connection.isOpen());
    }

    @Test
    void missingRequiredSecretIsRejectedWithoutInvokingHandler() {
        byte[] request = forwardRequest("/protected", null, null);
        Scenario scenario = newScenario(request, 0, OptionMap.EMPTY, "https", "correct-secret",
                100, null, false, false);

        scenario.handleEvent();

        assertEquals(0, scenario.handlerCalls.get());
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
    }

    @Test
    void suppliedRequiredSecretAllowsTheRequestToReachTheHandler() {
        byte[] request = forwardRequest("/protected", null, "correct-secret");
        Scenario scenario = newScenario(request, 0, OptionMap.EMPTY, "https", "correct-secret",
                100, null, false, false);

        scenario.handleEvent();

        assertEquals(1, scenario.handlerCalls.get());
        assertEquals("/protected", scenario.exchange.get().getRequestURI());
        assertTrue(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
    }

    @Test
    void requestLargerThanConfiguredHeaderLimitWritesBadRequestAndCloses() {
        OptionMap options = OptionMap.create(UndertowOptions.MAX_HEADER_SIZE, 5);
        Scenario scenario = newScenario(forwardRequest("/too-large", null, null), 0, options,
                "https", null, 100, null, false, false);

        scenario.handleEvent();

        assertArrayEquals(BAD_REQUEST_RESPONSE, scenario.sink.writtenBytes());
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.onlyBuffer().closed);
        assertEquals(0, scenario.handlerCalls.get());
    }

    @Test
    void parserFlaggedBadRequestEndsExchangeWithoutInvokingHandler() {
        byte[] request = forwardRequest("/too-many-headers", null, null, "X-One", "1");
        Scenario scenario = newScenario(request, 0, OptionMap.EMPTY, "https", null, 0, null,
                false, false);

        scenario.handleEvent();

        assertEquals(0, scenario.handlerCalls.get());
        assertFalse(scenario.connection.isOpen());
        assertTrue(scenario.bufferPool.allBuffers().stream().allMatch(b -> b.closed));
    }

    private static Scenario newScenario(byte[] input, int emptyResult, OptionMap options,
            String scheme, String secret, int maxHeaders, ConnectorStatisticsImpl statistics,
            boolean readShutdown, boolean writeShutdown) {
        return newScenario(input, emptyResult, options, scheme, secret, maxHeaders, statistics,
                readShutdown, writeShutdown, null);
    }

    private static Scenario newScenario(byte[] input, int emptyResult, OptionMap options,
            String scheme, String secret, int maxHeaders, ConnectorStatisticsImpl statistics,
            boolean readShutdown, boolean writeShutdown, AjpRequestParser suppliedParser) {
        TestSourceConduit source = new TestSourceConduit(input, emptyResult);
        source.readShutdown = readShutdown;
        TestSinkConduit sink = new TestSinkConduit();
        sink.writeShutdown = writeShutdown;

        TestStreamConnection channel = new TestStreamConnection(source, sink);
        TrackingByteBufferPool bufferPool = new TrackingByteBufferPool();
        AtomicInteger handlerCalls = new AtomicInteger();
        AtomicReference<HttpServerExchange> exchange = new AtomicReference<>();
        HttpHandler rootHandler = serverExchange -> {
            handlerCalls.incrementAndGet();
            exchange.set(serverExchange);
            serverExchange.dispatch(SameThreadExecutor.INSTANCE, () -> {
            });
        };
        AjpServerConnection connection = new AjpServerConnection(channel, bufferPool,
                rootHandler, options, BUFFER_SIZE);
        AjpRequestParser parser = suppliedParser != null ? suppliedParser
                : new AjpRequestParser("UTF-8", true, 100, maxHeaders, false, false, null, secret);
        AjpReadListener listener = new AjpReadListener(connection, scheme, parser, statistics);
        return new Scenario(source, sink, channel, bufferPool, connection, listener, handlerCalls,
                exchange);
    }

    private static byte[] controlPacket(int prefix) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        writeShort(out, 0x1234);
        writeShort(out, 0);
        out.write(prefix);
        return out.toByteArray();
    }

    private static byte[] forwardRequest(String requestUri, String queryString, String secret,
            String... headerPairs) {
        if (headerPairs.length % 2 != 0) {
            throw new IllegalArgumentException("Header pairs must have an even number of items");
        }
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        body.write(AjpRequestParser.FORWARD_REQUEST);
        body.write(2);
        writeString(body, "HTTP/1.1");
        writeString(body, requestUri);
        writeString(body, "127.0.0.1");
        writeString(body, "remote-host");
        writeString(body, "localhost");
        writeShort(body, 8080);
        body.write(0);
        writeShort(body, headerPairs.length / 2);
        for (int i = 0; i < headerPairs.length; i += 2) {
            writeString(body, headerPairs[i]);
            writeString(body, headerPairs[i + 1]);
        }
        if (queryString != null) {
            body.write(5);
            writeString(body, queryString);
        }
        if (secret != null) {
            body.write(12);
            writeString(body, secret);
        }
        body.write(0xFF);

        byte[] bodyBytes = body.toByteArray();
        ByteArrayOutputStream packet = new ByteArrayOutputStream();
        writeShort(packet, 0x1234);
        writeShort(packet, bodyBytes.length);
        packet.write(bodyBytes, 0, bodyBytes.length);
        return packet.toByteArray();
    }

    private static void writeString(ByteArrayOutputStream out, String value) {
        byte[] bytes = value.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        writeShort(out, bytes.length);
        out.write(bytes, 0, bytes.length);
        out.write(0);
    }

    private static void writeShort(ByteArrayOutputStream out, int value) {
        out.write((value >>> 8) & 0xFF);
        out.write(value & 0xFF);
    }

    private static byte[] concatenate(byte[] first, byte[] second) {
        byte[] result = new byte[first.length + second.length];
        System.arraycopy(first, 0, result, 0, first.length);
        System.arraycopy(second, 0, result, first.length, second.length);
        return result;
    }

    private static final class Scenario {
        final TestSourceConduit source;
        final TestSinkConduit sink;
        final TestStreamConnection channel;
        final TrackingByteBufferPool bufferPool;
        final AjpServerConnection connection;
        final AjpReadListener listener;
        final AtomicInteger handlerCalls;
        final AtomicReference<HttpServerExchange> exchange;

        Scenario(TestSourceConduit source, TestSinkConduit sink, TestStreamConnection channel,
                TrackingByteBufferPool bufferPool, AjpServerConnection connection,
                AjpReadListener listener, AtomicInteger handlerCalls,
                AtomicReference<HttpServerExchange> exchange) {
            this.source = source;
            this.sink = sink;
            this.channel = channel;
            this.bufferPool = bufferPool;
            this.connection = connection;
            this.listener = listener;
            this.handlerCalls = handlerCalls;
            this.exchange = exchange;
        }

        void handleEvent() {
            listener.handleEvent(channel.getSourceChannel());
        }
    }

    private static final class TestStreamConnection extends StreamConnection {
        private final SocketAddress peer = new InetSocketAddress("127.0.0.1", 12345);

        TestStreamConnection(StreamSourceConduit source, StreamSinkConduit sink) {
            super(ioThread);
            setSourceConduit(source);
            setSinkConduit(sink);
        }

        @Override
        protected void notifyWriteClosed() {
            try {
                getSinkChannel().shutdownWrites();
            } catch (IOException ignored) {
            }
        }

        @Override
        protected void notifyReadClosed() {
            try {
                getSourceChannel().shutdownReads();
            } catch (IOException ignored) {
            }
        }

        @Override
        public SocketAddress getPeerAddress() {
            return peer;
        }

        @Override
        public SocketAddress getLocalAddress() {
            return new InetSocketAddress("127.0.0.1", 8080);
        }
    }

    private static final class TestSourceConduit implements StreamSourceConduit {
        private final byte[] input;
        private final int emptyResult;
        private int position;
        private int readCalls;
        private int suspendCalls;
        private int resumeCalls;
        private int terminateReadsCalls;
        private boolean readResumed;
        private boolean readShutdown;
        private IOException readFailure;
        private ReadReadyHandler readReadyHandler;

        TestSourceConduit(byte[] input, int emptyResult) {
            this.input = input.clone();
            this.emptyResult = emptyResult;
        }

        @Override
        public long transferTo(long position, long count, FileChannel target) {
            return 0;
        }

        @Override
        public long transferTo(long count, ByteBuffer throughBuffer, StreamSinkChannel target) {
            return 0;
        }

        @Override
        public int read(ByteBuffer dst) throws IOException {
            readCalls++;
            if (readFailure != null) {
                throw readFailure;
            }
            if (position == input.length) {
                return emptyResult;
            }
            int count = Math.min(dst.remaining(), input.length - position);
            if (count == 0) {
                return 0;
            }
            dst.put(input, position, count);
            position += count;
            return count;
        }

        @Override
        public long read(ByteBuffer[] dsts, int offs, int len) throws IOException {
            long total = 0;
            for (int i = offs; i < offs + len; i++) {
                int res = read(dsts[i]);
                if (res <= 0) {
                    return total == 0 ? res : total;
                }
                total += res;
                if (position == input.length) {
                    break;
                }
            }
            return total;
        }

        @Override
        public void terminateReads() {
            terminateReadsCalls++;
            readShutdown = true;
        }

        @Override
        public boolean isReadShutdown() {
            return readShutdown;
        }

        @Override
        public void resumeReads() {
            resumeCalls++;
            readResumed = true;
        }

        @Override
        public void suspendReads() {
            suspendCalls++;
            readResumed = false;
        }

        @Override
        public void wakeupReads() {
            readResumed = true;
        }

        @Override
        public boolean isReadResumed() {
            return readResumed;
        }

        @Override
        public void awaitReadable() {
        }

        @Override
        public void awaitReadable(long time, TimeUnit timeUnit) {
        }

        @Override
        public XnioIoThread getReadThread() {
            return ioThread;
        }

        @Override
        public XnioWorker getWorker() {
            return worker;
        }

        @Override
        public void setReadReadyHandler(ReadReadyHandler handler) {
            this.readReadyHandler = handler;
        }
    }

    private static final class TestSinkConduit implements StreamSinkConduit {
        private final ByteArrayOutputStream written = new ByteArrayOutputStream();
        private int writeCalls;
        private int terminateWritesCalls;
        private boolean writeShutdown;
        private boolean writeResumed;
        private WriteReadyHandler writeReadyHandler;

        @Override
        public long transferFrom(FileChannel src, long position, long count) {
            return 0;
        }

        @Override
        public long transferFrom(StreamSourceChannel src, long count, ByteBuffer throughBuffer) {
            return 0;
        }

        @Override
        public int write(ByteBuffer src) {
            writeCalls++;
            int count = src.remaining();
            byte[] bytes = new byte[count];
            src.get(bytes);
            written.write(bytes, 0, bytes.length);
            return count;
        }

        @Override
        public long write(ByteBuffer[] srcs, int offs, int len) {
            long total = 0;
            for (int i = offs; i < offs + len; i++) {
                total += write(srcs[i]);
            }
            return total;
        }

        @Override
        public int writeFinal(ByteBuffer src) {
            return write(src);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offs, int len) {
            return write(srcs, offs, len);
        }

        @Override
        public void terminateWrites() {
            terminateWritesCalls++;
            writeShutdown = true;
        }

        @Override
        public boolean isWriteShutdown() {
            return writeShutdown;
        }

        @Override
        public void resumeWrites() {
            writeResumed = true;
        }

        @Override
        public void suspendWrites() {
            writeResumed = false;
        }

        @Override
        public void wakeupWrites() {
            writeResumed = true;
        }

        @Override
        public boolean isWriteResumed() {
            return writeResumed;
        }

        @Override
        public void awaitWritable() {
        }

        @Override
        public void awaitWritable(long time, TimeUnit timeUnit) {
        }

        @Override
        public XnioIoThread getWriteThread() {
            return ioThread;
        }

        @Override
        public XnioWorker getWorker() {
            return worker;
        }

        @Override
        public void setWriteReadyHandler(WriteReadyHandler handler) {
            this.writeReadyHandler = handler;
        }

        @Override
        public void truncateWrites() {
        }

        @Override
        public boolean flush() {
            return true;
        }

        byte[] writtenBytes() {
            return written.toByteArray();
        }
    }

    private static final class TrackingByteBufferPool implements ByteBufferPool {
        private final List<TrackingPooledByteBuffer> buffers = new ArrayList<>();

        @Override
        public PooledByteBuffer allocate() {
            TrackingPooledByteBuffer buffer = new TrackingPooledByteBuffer(
                    ByteBuffer.allocate(BUFFER_SIZE));
            buffers.add(buffer);
            return buffer;
        }

        @Override
        public ByteBufferPool getArrayBackedPool() {
            return this;
        }

        @Override
        public void close() {
        }

        @Override
        public int getBufferSize() {
            return BUFFER_SIZE;
        }

        @Override
        public boolean isDirect() {
            return false;
        }

        int allocations() {
            return buffers.size();
        }

        TrackingPooledByteBuffer onlyBuffer() {
            assertEquals(1, buffers.size());
            return buffers.get(0);
        }

        List<TrackingPooledByteBuffer> allBuffers() {
            return buffers;
        }
    }

    private static final class TrackingPooledByteBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        private boolean open = true;
        private boolean closed;

        TrackingPooledByteBuffer(ByteBuffer buffer) {
            this.buffer = buffer;
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closed = true;
            open = false;
        }

        @Override
        public boolean isOpen() {
            return open;
        }
    }
}
