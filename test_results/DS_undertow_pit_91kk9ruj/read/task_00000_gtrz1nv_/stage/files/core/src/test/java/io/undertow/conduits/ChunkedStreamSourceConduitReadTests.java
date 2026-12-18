package io.undertow.conduits;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.Closeable;
import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.ByteBuffer;
import java.nio.channels.ClosedChannelException;
import java.nio.channels.FileChannel;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.protocol.http.HttpAttachments;
import io.undertow.util.AbstractAttachable;
import io.undertow.util.HeaderMap;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.conduits.PushBackStreamSourceConduit;
import org.xnio.conduits.ReadReadyHandler;
import org.xnio.conduits.StreamSourceConduit;

/**
 * Behavioural tests for {@link ChunkedStreamSourceConduit#read(ByteBuffer)}.
 */
@Tag("io.undertow.testutils.category.UnitTest")
class ChunkedStreamSourceConduitReadTests {

    @Test
    @DisplayName("de-chunks payload across successive chunks and reports EOF only once")
    void readsPayloadAcrossChunksAndReportsEofOnce() throws Exception {
        Harness harness = harness("5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n", 1024);
        ByteBuffer dst = ByteBuffer.allocate(64);

        assertEquals(5, harness.conduit.read(dst));
        assertEquals("hello", text(dst));
        assertEquals(0, harness.finishEvents.get());
        assertFalse(harness.conduit.isFinished());

        dst.clear();
        assertEquals(6, harness.conduit.read(dst));
        assertEquals(" world", text(dst));
        assertEquals(0, harness.finishEvents.get());
        assertFalse(harness.conduit.isFinished());

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        assertEquals(1, harness.finishEvents.get());
        assertTrue(harness.conduit.isFinished());

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        assertEquals(1, harness.finishEvents.get(), "the finish listener must be invoked at most once");
        assertEquals(0, harness.closeable.closeCount);
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("reads a chunk whose frame, payload and terminator arrive in fragments")
    void readsFragmentedChunk() throws Exception {
        Harness harness = harnessWithReadLimit("4\r\nwiki\r\n0\r\n\r\n", 64, 2);
        ByteBuffer dst = ByteBuffer.allocate(32);

        assertEquals(0, harness.conduit.read(dst));
        assertEquals("", text(dst));

        dst.clear();
        assertEquals(4, harness.conduit.read(dst));
        assertEquals("wiki", text(dst));

        dst.clear();
        int result;
        int zeroResults = 0;
        do {
            result = harness.conduit.read(dst);
            if (result == 0) {
                zeroResults++;
            }
            dst.clear();
        } while (result >= 0);

        assertEquals(-1, result);
        assertTrue(zeroResults > 0, "fragmented terminal framing should be retried");
        assertEquals(1, harness.finishEvents.get());
        assertTrue(harness.conduit.isFinished());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("pushes unread chunk bytes back when the destination is smaller than a chunk")
    void pushesBackUnreadBytesForSmallDestination() throws Exception {
        Harness harness = harness("5\r\nhello\r\n0\r\n\r\n", 64);
        ByteBuffer dst = ByteBuffer.allocate(2);

        assertEquals(2, harness.conduit.read(dst));
        assertEquals("he", text(dst));

        dst.clear();
        assertEquals(2, harness.conduit.read(dst));
        assertEquals("ll", text(dst));

        dst.clear();
        assertEquals(1, harness.conduit.read(dst));
        assertEquals("o", text(dst));

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        assertEquals(1, harness.finishEvents.get());
        assertEquals(1, harness.source.readCalls, "pushed-back framing should be consumed through the push-back conduit");
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("returns zero without consuming input or notifying the listener when upstream is not ready")
    void returnsZeroWhenUpstreamReadReturnsZero() throws Exception {
        Harness harness = harness("1\r\na\r\n0\r\n\r\n", 64, ScriptedSourceConduit.READ_ZERO);

        ByteBuffer dst = ByteBuffer.allocate(8);
        assertEquals(0, harness.conduit.read(dst));
        assertEquals(0, harness.finishEvents.get());
        assertEquals(1, harness.source.readCalls);
        assertFalse(harness.conduit.isFinished());
        harness.assertAllBuffersReleased();

        dst.clear();
        assertEquals(1, harness.conduit.read(dst));
        assertEquals("a", text(dst));

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        assertEquals(1, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("rejects a closed conduit before allocating or reading")
    void closedConduitFailsBeforeReading() throws Exception {
        Harness harness = harness("1\r\na\r\n0\r\n\r\n", 64);
        Field closed = ChunkedStreamSourceConduit.class.getDeclaredField("closed");
        closed.setAccessible(true);
        closed.setBoolean(harness.conduit, true);

        assertThrows(ClosedChannelException.class, () -> harness.conduit.read(ByteBuffer.allocate(8)));
        assertEquals(0, harness.source.readCalls);
        assertEquals(0, harness.pool.allocated.size());
        assertEquals(1, harness.closeable.closeCount);
        assertEquals(0, harness.finishEvents.get());
    }

    @Test
    @DisplayName("turns an immediate upstream EOF into ClosedChannelException and closes the closeable")
    void immediateUpstreamEofFailsRead() {
        Harness harness = harness("", 64);

        assertThrows(ClosedChannelException.class, () -> harness.conduit.read(ByteBuffer.allocate(8)));
        assertEquals(1, harness.closeable.closeCount);
        assertEquals(0, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("turns EOF after partial payload into ClosedChannelException and restores the destination limit")
    void eofInTheMiddleOfChunkFailsRead() {
        Harness harness = harness("5\r\nhe", 64);
        ByteBuffer dst = ByteBuffer.allocate(10);

        assertThrows(ClosedChannelException.class, () -> harness.conduit.read(dst));
        assertEquals(10, dst.limit(), "read must restore the destination limit on failure");
        assertEquals(1, harness.closeable.closeCount);
        assertEquals(0, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("propagates upstream IOException after closing the closeable")
    void propagatesUpstreamIoException() {
        Harness harness = harness("", 64, ScriptedSourceConduit.THROW_IO);

        IOException failure = assertThrows(IOException.class, () -> harness.conduit.read(ByteBuffer.allocate(8)));
        assertEquals("scripted read failure", failure.getMessage());
        assertEquals(1, harness.closeable.closeCount);
        assertEquals(0, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("propagates upstream RuntimeException after closing the closeable")
    void propagatesUpstreamRuntimeException() {
        Harness harness = harness("", 64, ScriptedSourceConduit.THROW_RUNTIME);

        IllegalStateException failure = assertThrows(IllegalStateException.class,
                () -> harness.conduit.read(ByteBuffer.allocate(8)));
        assertEquals("scripted runtime failure", failure.getMessage());
        assertEquals(1, harness.closeable.closeCount);
        assertEquals(0, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("attaches trailers parsed from the terminal chunk")
    void attachesTrailers() throws Exception {
        Harness harness = harness("0\r\nX-Checksum: abc123\r\n\r\n", 64);
        ByteBuffer dst = ByteBuffer.allocate(8);

        assertEquals(-1, harness.conduit.read(dst));
        HeaderMap trailers = harness.attachable.getAttachment(HttpAttachments.REQUEST_TRAILERS);
        assertNotNull(trailers);
        assertEquals("abc123", trailers.getFirst("X-Checksum"));
        assertEquals(1, harness.finishEvents.get());
        assertTrue(harness.conduit.isFinished());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("accepts a chunk extension without exposing it as payload")
    void acceptsChunkExtensions() throws Exception {
        Harness harness = harness("5;name=value\r\nhello\r\n0\r\n\r\n", 64);
        ByteBuffer dst = ByteBuffer.allocate(16);

        assertEquals(5, harness.conduit.read(dst));
        assertEquals("hello", text(dst));

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        assertEquals(1, harness.finishEvents.get());
        harness.assertAllBuffersReleased();
    }

    @Test
    @DisplayName("leaves destination contents and limit unchanged when the destination has no space")
    void zeroRemainingDestinationDoesNotConsumeChunkData() throws Exception {
        Harness harness = harness("1\r\na\r\n0\r\n\r\n", 64);
        ByteBuffer dst = ByteBuffer.allocate(4);
        dst.position(1);
        dst.limit(1);

        assertEquals(0, harness.conduit.read(dst));
        assertEquals(1, dst.position());
        assertEquals(1, dst.limit());

        dst.clear();
        assertEquals(1, harness.conduit.read(dst));
        assertEquals("a", text(dst));

        dst.clear();
        assertEquals(-1, harness.conduit.read(dst));
        harness.assertAllBuffersReleased();
    }

    private static Harness harness(String wire, int bufferSize, int... script) {
        return new Harness(new ScriptedSourceConduit(wire.getBytes(UTF_8), Integer.MAX_VALUE, script), bufferSize);
    }

    private static Harness harnessWithReadLimit(String wire, int bufferSize, int readLimit) {
        return new Harness(new ScriptedSourceConduit(wire.getBytes(UTF_8), readLimit), bufferSize);
    }

    private static String text(ByteBuffer buffer) {
        ByteBuffer copy = buffer.duplicate();
        copy.flip();
        byte[] bytes = new byte[copy.remaining()];
        copy.get(bytes);
        return new String(bytes, UTF_8);
    }

    private static final class Harness {
        private final ScriptedSourceConduit source;
        private final TrackingBufferPool pool;
        private final TrackingCloseable closeable;
        private final AtomicInteger finishEvents = new AtomicInteger();
        private final AbstractAttachable attachable = new AbstractAttachable() { };
        private final ChunkedStreamSourceConduit conduit;

        private Harness(ScriptedSourceConduit source, int bufferSize) {
            this.source = source;
            PushBackStreamSourceConduit pushBack = new PushBackStreamSourceConduit(source);
            pool = new TrackingBufferPool(bufferSize);
            closeable = new TrackingCloseable();
            conduit = new ChunkedStreamSourceConduit(pushBack, pushBack, pool,
                    ignored -> finishEvents.incrementAndGet(), attachable, closeable);
        }

        private void assertAllBuffersReleased() {
            assertFalse(pool.allocated.isEmpty(), "read should have allocated an internal buffer");
            for (TrackingPooledByteBuffer buffer : pool.allocated) {
                assertFalse(buffer.isOpen(), "every pooled buffer must be returned or closed");
                assertEquals(1, buffer.closeCount, "a pooled buffer must not be closed twice");
            }
        }
    }

    private static final class TrackingBufferPool implements ByteBufferPool {
        private final int bufferSize;
        private final List<TrackingPooledByteBuffer> allocated = new ArrayList<>();

        private TrackingBufferPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            TrackingPooledByteBuffer buffer = new TrackingPooledByteBuffer(ByteBuffer.allocate(bufferSize));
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
    }

    private static final class TrackingPooledByteBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        private int closeCount;

        private TrackingPooledByteBuffer(ByteBuffer buffer) {
            this.buffer = buffer;
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closeCount++;
        }

        @Override
        public boolean isOpen() {
            return closeCount == 0;
        }
    }

    private static final class TrackingCloseable implements Closeable {
        private int closeCount;

        @Override
        public void close() {
            closeCount++;
        }
    }

    private static final class ScriptedSourceConduit implements StreamSourceConduit {
        private static final int READ_ZERO = 0;
        private static final int READ_EOF = -1;
        private static final int THROW_IO = -2;
        private static final int THROW_RUNTIME = -3;

        private final byte[] data;
        private final int defaultReadLimit;
        private final Deque<Integer> script = new ArrayDeque<>();
        private int position;
        private int readCalls;

        private ScriptedSourceConduit(byte[] data, int defaultReadLimit, int... script) {
            this.data = data;
            this.defaultReadLimit = defaultReadLimit;
            for (int step : script) {
                this.script.addLast(step);
            }
        }

        @Override
        public int read(ByteBuffer dst) throws IOException {
            readCalls++;
            if (!script.isEmpty()) {
                int step = script.removeFirst();
                if (step == READ_ZERO) {
                    return 0;
                }
                if (step == READ_EOF) {
                    return -1;
                }
                if (step == THROW_IO) {
                    throw new IOException("scripted read failure");
                }
                if (step == THROW_RUNTIME) {
                    throw new IllegalStateException("scripted runtime failure");
                }
                return copy(dst, Math.min(step, Math.min(defaultReadLimit, dst.remaining())));
            }
            return copy(dst, Math.min(defaultReadLimit, dst.remaining()));
        }

        private int copy(ByteBuffer dst, int requested) {
            if (requested <= 0 || position == data.length) {
                return position == data.length ? -1 : 0;
            }
            int count = Math.min(requested, data.length - position);
            dst.put(data, position, count);
            position += count;
            return count;
        }

        @Override
        public long read(ByteBuffer[] dsts, int offset, int length) {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferTo(long position, long count, FileChannel target) {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferTo(long count, ByteBuffer throughBuffer, StreamSinkChannel target) {
            throw new UnsupportedOperationException();
        }

        @Override
        public void terminateReads() {
        }

        @Override
        public boolean isReadShutdown() {
            return false;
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
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }
    }
}
