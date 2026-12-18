package io.undertow.io;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.ServerConnection;
import io.undertow.util.HeaderMap;
import io.undertow.util.Headers;
import io.undertow.util.Methods;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.Configurable;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.conduits.ConduitStreamSinkChannel;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.WriteReadyHandler;

@Tag("io.undertow.testutils.category.UnitTest")
class UndertowOutputStreamWriteTests {

    @Test
    void zeroOrNegativeLengthDoesNotAllocateOrWrite() throws Exception {
        TestContext context = newContext(8);

        context.output().write(new byte[]{1, 2, 3}, 1, 0);
        context.output().write(new byte[]{1, 2, 3}, 0, -1);

        assertEquals(0, context.output().getBytesWritten());
        assertEquals(0, context.pool().allocated().size());
        assertEquals(0, context.responseChannelCalls());
        assertEquals(0, context.conduit().bytes().length);
    }

    @Test
    void writeFromIoThreadIsRejectedBeforeAllocation() {
        TestContext context = newContext(8);
        when(context.exchange().isInIoThread()).thenReturn(true);

        IllegalStateException exception = assertThrows(IllegalStateException.class,
                () -> context.output().write(new byte[]{1}));

        assertTrue(exception.getMessage().contains("blocking IO from the IO thread"));
        assertEquals(0, context.pool().allocated().size());
        assertEquals(0, context.responseChannelCalls());
    }

    @Test
    void writeAfterCloseIsRejectedBeforeAllocation() throws Exception {
        TestContext context = newContext(8);
        context.output().close();

        IOException exception = assertThrows(IOException.class,
                () -> context.output().write(new byte[]{1}));

        assertTrue(exception.getMessage().contains("Stream is closed"));
        assertEquals(0, context.output().getBytesWritten());
        assertEquals(0, context.pool().allocated().size());
        assertEquals(0, context.conduit().bytes().length);
    }

    @Test
    void shortWriteIsBufferedUntilFlush() throws Exception {
        TestContext context = newContext(8);

        context.output().write("abc".getBytes(StandardCharsets.UTF_8));

        assertEquals(3, context.output().getBytesWritten());
        assertEquals(1, context.pool().allocated().size());
        assertEquals(0, context.responseChannelCalls());
        assertEquals(0, context.conduit().writeCalls());

        context.output().flush();

        assertEquals("abc", context.conduit().text());
        assertEquals(1, context.responseChannelCalls());
        assertEquals(1, context.conduit().writeCalls());
        assertEquals(1, context.conduit().flushCalls());
        assertFalse(context.conduit().writesShutdown);
    }

    @Test
    void writeThatExactlyFillsBufferWritesItAndKeepsBufferReusable() throws Exception {
        TestContext context = newContext(4);

        context.output().write("abcd".getBytes(StandardCharsets.UTF_8));

        assertEquals(4, context.output().getBytesWritten());
        assertEquals("abcd", context.conduit().text());
        assertEquals(1, context.responseChannelCalls());
        assertEquals(1, context.conduit().writeCalls());

        context.output().write("XY".getBytes(StandardCharsets.UTF_8));

        assertEquals("abcd", context.conduit().text());
        assertEquals(1, context.conduit().writeCalls());
        assertEquals(6, context.output().getBytesWritten());

        context.output().flush();

        assertEquals("abcdXY", context.conduit().text());
        assertEquals(2, context.conduit().writeCalls());
    }

    @Test
    void writeThatCompletesContentLengthFlushesAndClosesStream() throws Exception {
        TestContext context = newContext(8, 5);

        context.output().write("ab".getBytes(StandardCharsets.UTF_8));
        assertEquals(2, context.output().getBytesWritten());
        assertFalse(context.conduit().writesShutdown);

        context.output().write("cde".getBytes(StandardCharsets.UTF_8));

        assertEquals("abcde", context.conduit().text());
        assertEquals(5, context.output().getBytesWritten());
        assertTrue(context.conduit().writesShutdown);
        assertTrue(context.conduit().flushCalls() >= 1);
        assertEquals("5", context.exchange().getResponseHeaders().getFirst(Headers.CONTENT_LENGTH));
        assertEquals(1, context.pool().allocated().get(0).closeCount());

        IOException exception = assertThrows(IOException.class,
                () -> context.output().write("x".getBytes(StandardCharsets.UTF_8)));
        assertTrue(exception.getMessage().contains("Stream is closed"));
    }

    @Test
    void finalContentLengthWriteLargerThanBufferUsesDirectWriteAndCloses() throws Exception {
        TestContext context = newContext(4, 6);

        context.output().write("abcdef".getBytes(StandardCharsets.UTF_8));

        assertEquals("abcdef", context.conduit().text());
        assertEquals(6, context.output().getBytesWritten());
        assertTrue(context.conduit().writesShutdown);
        assertEquals(2, context.pool().allocated().size());
        for (TrackingPooledBuffer pooled : context.pool().allocated()) {
            assertEquals(1, pooled.closeCount());
        }
    }

    @Test
    void oversizedWriteReusesBuffersUntilAllContentIsWritten() throws Exception {
        TestContext context = newContext(4);
        byte[] data = sequentialBytes(45);

        context.output().write(data);

        assertArrayEquals(data, context.conduit().bytes());
        assertEquals(45, context.output().getBytesWritten());
        assertEquals(1, context.responseChannelCalls());
        assertEquals(2, context.conduit().writeCalls());
        assertEquals(11, context.pool().allocated().size());
        assertEquals(0, context.pool().allocated().get(0).closeCount());
        for (int i = 1; i < context.pool().allocated().size(); i++) {
            assertEquals(1, context.pool().allocated().get(i).closeCount());
        }
    }

    @Test
    void oversizedWritePreservesBytesAlreadyBuffered() throws Exception {
        TestContext context = newContext(5);

        context.output().write("ab".getBytes(StandardCharsets.UTF_8));
        context.output().write("cdefgh".getBytes(StandardCharsets.UTF_8));

        assertEquals("abcdefgh", context.conduit().text());
        assertEquals(8, context.output().getBytesWritten());
        assertEquals(2, context.pool().allocated().size());
        assertEquals(0, context.pool().allocated().get(0).closeCount());
        for (int i = 1; i < context.pool().allocated().size(); i++) {
            assertEquals(1, context.pool().allocated().get(i).closeCount());
        }
    }

    @Test
    void channelFailureDuringOversizedWriteClosesTemporaryBuffers() {
        TestContext context = newContext(4);
        context.conduit().failWrites = true;

        IOException exception = assertThrows(IOException.class,
                () -> context.output().write(new byte[13]));

        assertEquals("simulated channel failure", exception.getMessage());
        assertEquals(0, context.output().getBytesWritten());
        assertEquals(4, context.pool().allocated().size());
        assertEquals(0, context.pool().allocated().get(0).closeCount());
        for (int i = 1; i < context.pool().allocated().size(); i++) {
            assertEquals(1, context.pool().allocated().get(i).closeCount());
        }
    }

    @Test
    void invalidBoundsAreRejectedWithoutWritingOrCountingBytes() {
        TestContext context = newContext(8);

        assertThrows(IndexOutOfBoundsException.class,
                () -> context.output().write(new byte[]{1, 2, 3}, 1, 3));

        assertEquals(0, context.output().getBytesWritten());
        assertEquals(1, context.pool().allocated().size());
        assertEquals(0, context.conduit().writeCalls());
        assertEquals(0, context.conduit().bytes().length);
    }

    @Test
    void stalledChannelIsAwaitedAndThenWritten() throws Exception {
        TestContext context = newContext(4);
        context.conduit().zeroWriteResponses = 1;

        context.output().write("abcd".getBytes(StandardCharsets.UTF_8));

        assertEquals("abcd", context.conduit().text());
        assertEquals(1, context.conduit().awaitWritableCalls());
        assertEquals(2, context.conduit().writeCalls());
        assertEquals(4, context.output().getBytesWritten());
    }

    private static byte[] sequentialBytes(int length) {
        byte[] data = new byte[length];
        for (int i = 0; i < length; i++) {
            data[i] = (byte) i;
        }
        return data;
    }

    private static TestContext newContext(int bufferSize) {
        return newContext(bufferSize, -1);
    }

    private static TestContext newContext(int bufferSize, long contentLength) {
        RecordingConduit conduit = new RecordingConduit();
        StreamSinkChannel channel = new ConduitStreamSinkChannel(Configurable.EMPTY, conduit);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(bufferSize);
        ServerConnection connection = mock(ServerConnection.class);
        when(connection.getByteBufferPool()).thenReturn(pool);

        AtomicInteger responseChannelCalls = new AtomicInteger();
        HttpServerExchange exchange = mock(HttpServerExchange.class);
        when(exchange.getConnection()).thenReturn(connection);
        when(exchange.getResponseChannel()).thenAnswer(invocation -> {
            responseChannelCalls.incrementAndGet();
            return channel;
        });
        HeaderMap responseHeaders = new HeaderMap();
        if (contentLength >= 0) {
            responseHeaders.put(Headers.CONTENT_LENGTH, Long.toString(contentLength));
        }
        when(exchange.getResponseHeaders()).thenReturn(responseHeaders);
        when(exchange.getRequestMethod()).thenReturn(Methods.GET);
        when(exchange.getResponseContentLength()).thenReturn(contentLength);

        return new TestContext(exchange, new UndertowOutputStream(exchange), conduit, pool,
                responseChannelCalls);
    }

    private static final class TestContext {
        private final HttpServerExchange exchange;
        private final UndertowOutputStream output;
        private final RecordingConduit conduit;
        private final TrackingByteBufferPool pool;
        private final AtomicInteger responseChannelCalls;

        private TestContext(HttpServerExchange exchange, UndertowOutputStream output,
                            RecordingConduit conduit, TrackingByteBufferPool pool,
                            AtomicInteger responseChannelCalls) {
            this.exchange = exchange;
            this.output = output;
            this.conduit = conduit;
            this.pool = pool;
            this.responseChannelCalls = responseChannelCalls;
        }

        HttpServerExchange exchange() {
            return exchange;
        }

        UndertowOutputStream output() {
            return output;
        }

        RecordingConduit conduit() {
            return conduit;
        }

        TrackingByteBufferPool pool() {
            return pool;
        }

        int responseChannelCalls() {
            return responseChannelCalls.get();
        }
    }

    private static final class TrackingByteBufferPool implements ByteBufferPool {
        private final int bufferSize;
        private final List<TrackingPooledBuffer> allocated = new ArrayList<>();

        private TrackingByteBufferPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            TrackingPooledBuffer buffer = new TrackingPooledBuffer(bufferSize);
            allocated.add(buffer);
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
            return bufferSize;
        }

        @Override
        public boolean isDirect() {
            return false;
        }

        List<TrackingPooledBuffer> allocated() {
            return allocated;
        }
    }

    private static final class TrackingPooledBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        private boolean open = true;
        private int closeCount;

        private TrackingPooledBuffer(int bufferSize) {
            this.buffer = ByteBuffer.allocate(bufferSize);
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closeCount++;
            open = false;
        }

        @Override
        public boolean isOpen() {
            return open;
        }

        int closeCount() {
            return closeCount;
        }
    }

    private static final class RecordingConduit implements StreamSinkConduit {
        private final ByteArrayOutputStream output = new ByteArrayOutputStream();
        private int writeCalls;
        private int flushCalls;
        private int awaitWritableCalls;
        private int zeroWriteResponses;
        private boolean writesShutdown;
        private boolean failWrites;

        @Override
        public long transferFrom(FileChannel source, long position, long count) {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferFrom(org.xnio.channels.StreamSourceChannel source, long count, ByteBuffer throughBuffer) {
            throw new UnsupportedOperationException();
        }

        @Override
        public int write(ByteBuffer src) throws IOException {
            writeCalls++;
            if (failWrites) {
                throw new IOException("simulated channel failure");
            }
            if (zeroWriteResponses > 0) {
                zeroWriteResponses--;
                return 0;
            }
            return consume(src);
        }

        @Override
        public long write(ByteBuffer[] srcs, int offs, int len) throws IOException {
            writeCalls++;
            if (failWrites) {
                throw new IOException("simulated channel failure");
            }
            long written = 0;
            for (int i = offs; i < offs + len; i++) {
                written += consume(srcs[i]);
            }
            return written;
        }

        @Override
        public int writeFinal(ByteBuffer src) throws IOException {
            writeCalls++;
            if (failWrites) {
                throw new IOException("simulated channel failure");
            }
            return consume(src);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offs, int len) throws IOException {
            writeCalls++;
            if (failWrites) {
                throw new IOException("simulated channel failure");
            }
            long written = 0;
            for (int i = offs; i < offs + len; i++) {
                written += consume(srcs[i]);
            }
            return written;
        }

        private int consume(ByteBuffer source) {
            int count = source.remaining();
            if (count == 0) {
                return 0;
            }
            byte[] bytes = new byte[count];
            source.get(bytes);
            output.write(bytes, 0, bytes.length);
            return count;
        }

        @Override
        public void terminateWrites() {
            writesShutdown = true;
        }

        @Override
        public boolean isWriteShutdown() {
            return writesShutdown;
        }

        @Override
        public void resumeWrites() {
        }

        @Override
        public void suspendWrites() {
        }

        @Override
        public void wakeupWrites() {
        }

        @Override
        public boolean isWriteResumed() {
            return false;
        }

        @Override
        public void awaitWritable() {
            awaitWritableCalls++;
        }

        @Override
        public void awaitWritable(long time, TimeUnit unit) {
            awaitWritableCalls++;
        }

        @Override
        public XnioIoThread getWriteThread() {
            return null;
        }

        @Override
        public void setWriteReadyHandler(WriteReadyHandler handler) {
        }

        @Override
        public void truncateWrites() {
        }

        @Override
        public boolean flush() {
            flushCalls++;
            return true;
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }

        byte[] bytes() {
            return output.toByteArray();
        }

        String text() {
            return new String(bytes(), StandardCharsets.UTF_8);
        }

        int writeCalls() {
            return writeCalls;
        }

        int flushCalls() {
            return flushCalls;
        }

        int awaitWritableCalls() {
            return awaitWritableCalls;
        }
    }
}
