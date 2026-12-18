package io.undertow.server.protocol.framed;

import static java.nio.charset.StandardCharsets.US_ASCII;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Deque;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.xnio.OptionMap;
import org.xnio.XnioExecutor;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.StreamConnection;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.channels.StreamSourceChannel;
import org.xnio.conduits.ReadReadyHandler;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.StreamSourceConduit;
import org.xnio.conduits.WriteReadyHandler;

class AbstractFramedStreamSinkChannelFlushCompleteTests {

    private TestFramedChannel framedChannel;
    private TestSinkChannel sink;

    @BeforeEach
    void setUp() {
        framedChannel = new TestFramedChannel(new TestByteBufferPool(8));
        sink = new TestSinkChannel(framedChannel);
    }

    @Test
    void transfersUnsentBytesToWriteBufferWhenFrameIsNotFinal() throws Exception {
        assertEquals(8, sink.write(ByteBuffer.wrap("abcdefgh".getBytes(US_ASCII))));
        assertTrue(sink.isBufferFull());
        assertTrue(sink.isReadyForFlush());
        assertEquals(1, framedChannel.queuedFrames());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(3, headerBuffer, false));
        assertSame(sink.frameHeader(), sink.getFrameHeader());

        ByteBuffer partiallyWrittenBody = sink.getBuffer();
        partiallyWrittenBody.limit(5);
        partiallyWrittenBody.position(5);

        sink.flushComplete();

        assertFalse(sink.isBufferFull(), "flushComplete must clear the buffer-full flag");
        assertFalse(sink.isReadyForFlush());
        assertEquals(1, framedChannel.queuedFrames(), "a non-final frame must not be re-queued");
        assertEquals(1, headerBuffer.closeCount());
        assertEquals(1, sink.flushCompleteCalls());
        assertEquals(Boolean.FALSE, sink.lastFlushCompleteFinalFrame());

        assertEquals(3, sink.write(ByteBuffer.wrap("XYZ".getBytes(US_ASCII))));
        assertFalse(sink.flush());
        assertArrayEquals("fghXYZ".getBytes(US_ASCII), remainingBytes(sink.getBuffer()),
                "the bytes not written by the previous flush must be retained and precede new writes");
    }

    @Test
    void reQueuesFinalFrameWhenOnlyPartOfItsBodyWasWritten() throws Exception {
        TrackingPooledByteBuffer body = new TrackingPooledByteBuffer(ByteBuffer.wrap("abcdef".getBytes(US_ASCII)));
        assertTrue(sink.send(body));
        sink.shutdownWrites();

        assertTrue(sink.isFinalFrameQueued());
        assertTrue(sink.isReadyForFlush());
        assertEquals(1, framedChannel.queuedFrames());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(3, headerBuffer, false));

        ByteBuffer partiallyWrittenBody = sink.getBuffer();
        partiallyWrittenBody.limit(3);
        partiallyWrittenBody.position(3);

        sink.flushComplete();

        assertTrue(sink.isReadyForFlush(), "the final frame must be made ready for flushing again");
        assertTrue(sink.isFinalFrameQueued());
        assertTrue(sink.isWritesShutdown());
        assertEquals(2, framedChannel.queuedFrames(), "the final frame must be re-queued");
        assertEquals(0, body.closeCount(), "the retained body is re-used instead of being closed");
        assertEquals(1, headerBuffer.closeCount());
        assertEquals(1, sink.flushCompleteCalls());
        assertEquals(Boolean.FALSE, sink.lastFlushCompleteFinalFrame());
        assertArrayEquals("def".getBytes(US_ASCII), remainingBytes(sink.getBuffer()));
    }

    @Test
    void marksChannelFullyFlushedAndInvokesFinalListenersForClosedFinalFrame() throws Exception {
        TrackingPooledByteBuffer body = new TrackingPooledByteBuffer(ByteBuffer.wrap("body".getBytes(US_ASCII)));
        assertTrue(sink.send(body));
        sink.shutdownWrites();
        assertTrue(sink.isFinalFrameQueued());

        AtomicInteger writeListenerCalls = new AtomicInteger();
        AtomicInteger closeListenerCalls = new AtomicInteger();
        sink.getWriteSetter().set(channel -> writeListenerCalls.incrementAndGet());
        sink.getCloseSetter().set(channel -> closeListenerCalls.incrementAndGet());
        sink.resumeWrites();
        assertTrue(sink.isWriteResumed());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(0, headerBuffer, false));
        ByteBuffer bodyBuffer = sink.getBuffer();
        bodyBuffer.position(bodyBuffer.limit());

        sink.flushComplete();

        assertEquals(1, writeListenerCalls.get(), "the write listener is notified once more for a closed final frame");
        assertEquals(1, closeListenerCalls.get());
        assertEquals(1, body.closeCount());
        assertEquals(1, headerBuffer.closeCount());
        assertEquals(1, sink.flushCompleteCalls());
        assertEquals(Boolean.TRUE, sink.lastFlushCompleteFinalFrame());
        assertFalse(sink.isReadyForFlush());
        assertTrue(sink.isWritesShutdown());
        assertEquals(1, framedChannel.queuedFrames(), "a closed final frame is not re-queued");

        assertTrue(sink.flush());
        assertFalse(sink.isOpen(), "fullyFlushed is observed by the next flush() call");
    }

    @Test
    void closesBodyAndClearsFinalFrameWhenAnotherFrameIsRequired() throws Exception {
        TrackingPooledByteBuffer body = new TrackingPooledByteBuffer(ByteBuffer.wrap("body".getBytes(US_ASCII)));
        assertTrue(sink.send(body));
        sink.shutdownWrites();
        assertTrue(sink.isFinalFrameQueued());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(0, headerBuffer, true));
        ByteBuffer bodyBuffer = sink.getBuffer();
        bodyBuffer.position(bodyBuffer.limit());

        sink.flushComplete();

        assertEquals(1, body.closeCount());
        assertEquals(1, headerBuffer.closeCount());
        assertFalse(sink.isFinalFrameQueued(), "another protocol frame must be queued instead of retaining the final marker");
        assertFalse(sink.isReadyForFlush());
        assertTrue(sink.isWritesShutdown());
        assertEquals(1, framedChannel.queuedFrames());
        assertEquals(1, sink.flushCompleteCalls());
        assertEquals(Boolean.FALSE, sink.lastFlushCompleteFinalFrame());
    }

    @Test
    void closesCompletedNonFinalBody() throws Exception {
        TrackingPooledByteBuffer body = new TrackingPooledByteBuffer(ByteBuffer.wrap("body".getBytes(US_ASCII)));
        assertTrue(sink.send(body));

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(0, headerBuffer, false));
        ByteBuffer bodyBuffer = sink.getBuffer();
        bodyBuffer.position(bodyBuffer.limit());
        assertFalse(sink.isFinalFrameQueued());

        sink.flushComplete();

        assertEquals(1, body.closeCount());
        assertEquals(1, headerBuffer.closeCount());
        assertFalse(sink.isReadyForFlush());
        assertFalse(sink.isWritesShutdown());
        assertEquals(0, framedChannel.queuedFrames());
        assertEquals(1, sink.flushCompleteCalls());
        assertEquals(Boolean.FALSE, sink.lastFlushCompleteFinalFrame());
    }

    @Test
    void wakesThreadsWaitingForWritableAfterFlushCompletes() throws Exception {
        assertEquals(8, sink.write(ByteBuffer.wrap("abcdefgh".getBytes(US_ASCII))));
        assertTrue(sink.isReadyForFlush());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(0, headerBuffer, false));
        ByteBuffer bodyBuffer = sink.getBuffer();
        bodyBuffer.position(bodyBuffer.limit());

        AtomicReference<Throwable> failure = new AtomicReference<>();
        Thread waiter = new Thread(() -> {
            try {
                sink.awaitWritable(30, TimeUnit.SECONDS);
            } catch (Throwable t) {
                failure.set(t);
            }
        }, "flush-complete-waiter");
        waiter.setDaemon(true);
        waiter.start();

        try {
            waitUntilWaiting(waiter);
            sink.flushComplete();
            waiter.join(TimeUnit.SECONDS.toMillis(5));
            assertFalse(waiter.isAlive(), "flushComplete must notify awaitWritable waiters");
            assertNull(failure.get());
            assertEquals(1, headerBuffer.closeCount());
        } finally {
            if (waiter.isAlive()) {
                waiter.interrupt();
            }
        }
    }

    @Test
    void wakesWriteListenerWhenWritesRemainResumed() throws Exception {
        assertEquals(8, sink.write(ByteBuffer.wrap("abcdefgh".getBytes(US_ASCII))));
        assertTrue(sink.isReadyForFlush());

        AtomicInteger writeListenerCalls = new AtomicInteger();
        sink.getWriteSetter().set(channel -> {
            writeListenerCalls.incrementAndGet();
            channel.suspendWrites();
        });
        sink.resumeWrites();
        assertTrue(sink.isWriteResumed());
        assertEquals(0, writeListenerCalls.get());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(0, headerBuffer, false));
        ByteBuffer bodyBuffer = sink.getBuffer();
        bodyBuffer.position(bodyBuffer.limit());

        sink.flushComplete();

        assertEquals(1, writeListenerCalls.get());
        assertFalse(sink.isWriteResumed());
        assertFalse(sink.isReadyForFlush());
        assertEquals(1, headerBuffer.closeCount());
        assertEquals(Boolean.FALSE, sink.lastFlushCompleteFinalFrame());
    }

    @Test
    void propagatesQueueFailureWhileReQueuingFinalFrame() throws Exception {
        TrackingPooledByteBuffer body = new TrackingPooledByteBuffer(ByteBuffer.wrap("abcdef".getBytes(US_ASCII)));
        assertTrue(sink.send(body));
        sink.shutdownWrites();
        assertEquals(1, framedChannel.queuedFrames());

        TrackingPooledByteBuffer headerBuffer = headerBuffer();
        sink.setFrameHeader(new SendFrameHeader(3, headerBuffer, false));
        ByteBuffer partiallyWrittenBody = sink.getBuffer();
        partiallyWrittenBody.limit(3);
        partiallyWrittenBody.position(3);

        IOException expected = new IOException("queue failed");
        framedChannel.failNextQueueWith(expected);

        IOException actual = assertThrows(IOException.class, sink::flushComplete);
        assertSame(expected, actual);
        assertEquals(0, sink.flushCompleteCalls(), "handleFlushComplete is not reached when re-queuing fails");
    }

    private TrackingPooledByteBuffer headerBuffer() {
        return new TrackingPooledByteBuffer(ByteBuffer.wrap(new byte[]{1, 2, 3, 4}));
    }

    private static byte[] remainingBytes(ByteBuffer buffer) {
        ByteBuffer copy = buffer.duplicate();
        byte[] result = new byte[copy.remaining()];
        copy.get(result);
        return result;
    }

    private static void waitUntilWaiting(Thread thread) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (thread.getState() != Thread.State.WAITING && thread.getState() != Thread.State.TIMED_WAITING
                && System.nanoTime() < deadline) {
            Thread.sleep(5);
        }
        assertTrue(thread.getState() == Thread.State.WAITING || thread.getState() == Thread.State.TIMED_WAITING,
                "waiter did not enter awaitWritable");
    }

    private static final class TestSinkChannel extends AbstractFramedStreamSinkChannel<TestFramedChannel, TestSourceChannel, TestSinkChannel> {

        private SendFrameHeader frameHeader;
        private int flushCompleteCalls;
        private Boolean lastFlushCompleteFinalFrame;

        TestSinkChannel(TestFramedChannel channel) {
            super(channel);
        }

        void setFrameHeader(SendFrameHeader frameHeader) throws IOException {
            this.frameHeader = frameHeader;
            getFrameHeader();
        }

        SendFrameHeader frameHeader() {
            return frameHeader;
        }

        int flushCompleteCalls() {
            return flushCompleteCalls;
        }

        Boolean lastFlushCompleteFinalFrame() {
            return lastFlushCompleteFinalFrame;
        }

        @Override
        protected SendFrameHeader createFrameHeader() {
            return frameHeader;
        }

        @Override
        protected boolean isLastFrame() {
            return false;
        }

        @Override
        protected void handleFlushComplete(boolean finalFrame) {
            flushCompleteCalls++;
            lastFlushCompleteFinalFrame = finalFrame;
        }
    }

    private static final class TestSourceChannel extends AbstractFramedStreamSourceChannel<TestFramedChannel, TestSourceChannel, TestSinkChannel> {
        TestSourceChannel(TestFramedChannel channel) {
            super(channel);
        }
    }

    private static final class TestFramedChannel extends AbstractFramedChannel<TestFramedChannel, TestSourceChannel, TestSinkChannel> {

        private final List<TestSinkChannel> queued = new ArrayList<>();
        private IOException nextQueueFailure;

        TestFramedChannel(ByteBufferPool bufferPool) {
            super(new TestStreamConnection(new DirectIoThread()), bufferPool,
                    new TestFramePriority(), null, OptionMap.EMPTY);
        }

        void failNextQueueWith(IOException failure) {
            nextQueueFailure = failure;
        }

        int queuedFrames() {
            return queued.size();
        }

        @Override
        protected void queueFrame(TestSinkChannel channel) throws IOException {
            if (nextQueueFailure != null) {
                IOException failure = nextQueueFailure;
                nextQueueFailure = null;
                throw failure;
            }
            queued.add(channel);
        }

        @Override
        protected TestSourceChannel createChannel(FrameHeaderData frameHeaderData, PooledByteBuffer frameData) {
            return null;
        }

        @Override
        protected FrameHeaderData parseFrame(ByteBuffer data) {
            return null;
        }

        @Override
        protected boolean isLastFrameReceived() {
            return false;
        }

        @Override
        protected boolean isLastFrameSent() {
            return false;
        }

        @Override
        protected void handleBrokenSourceChannel(Throwable e) {
        }

        @Override
        protected void handleBrokenSinkChannel(Throwable e) {
        }

        @Override
        protected void closeSubChannels() {
        }

        @Override
        protected Collection<AbstractFramedStreamSourceChannel<TestFramedChannel, TestSourceChannel, TestSinkChannel>> getReceivers() {
            return Collections.emptyList();
        }
    }

    private static final class TestFramePriority implements FramePriority<TestFramedChannel, TestSourceChannel, TestSinkChannel> {
        @Override
        public boolean insertFrame(TestSinkChannel newFrame, List<TestSinkChannel> pendingFrames) {
            pendingFrames.add(newFrame);
            return true;
        }

        @Override
        public void frameAdded(TestSinkChannel addedFrame, List<TestSinkChannel> pendingFrames, Deque<TestSinkChannel> holdFrames) {
        }
    }

    private static final class TestByteBufferPool implements ByteBufferPool {

        private final int bufferSize;

        TestByteBufferPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            return new TrackingPooledByteBuffer(ByteBuffer.allocate(bufferSize));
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
        private final AtomicInteger closeCount = new AtomicInteger();

        TrackingPooledByteBuffer(ByteBuffer buffer) {
            this.buffer = buffer;
        }

        int closeCount() {
            return closeCount.get();
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closeCount.incrementAndGet();
        }

        @Override
        public boolean isOpen() {
            return closeCount.get() == 0;
        }
    }

    private static final class DirectIoThread extends XnioIoThread {

        DirectIoThread() {
            super(null, 0, "undertow-flush-complete-test-io");
        }

        @Override
        public void execute(Runnable command) {
            command.run();
        }

        @Override
        public XnioExecutor.Key executeAfter(Runnable command, long delay, TimeUnit timeUnit) {
            command.run();
            return XnioExecutor.Key.IMMEDIATE;
        }

        @Override
        public XnioExecutor.Key executeAtInterval(Runnable command, long delay, TimeUnit timeUnit) {
            return XnioExecutor.Key.IMMEDIATE;
        }
    }

    private static final class TestStreamConnection extends StreamConnection {
        TestStreamConnection(XnioIoThread ioThread) {
            super(ioThread);
            setSourceConduit(new TestReadConduit());
            setSinkConduit(new TestWriteConduit());
        }


        public java.net.SocketAddress getLocalAddress() {
            return null;
        }


        public java.net.SocketAddress getPeerAddress() {
            return null;
        }
    }

    private static final class TestReadConduit implements StreamSourceConduit {

        @Override
        public long transferTo(long position, long count, FileChannel target) {
            return 0;
        }

        @Override
        public long transferTo(long count, ByteBuffer throughBuffer, StreamSinkChannel target) {
            return 0;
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

    private static final class TestWriteConduit implements StreamSinkConduit {

        @Override
        public long transferFrom(FileChannel src, long position, long count) {
            return 0;
        }

        @Override
        public long transferFrom(StreamSourceChannel source, long count, ByteBuffer throughBuffer) {
            return 0;
        }

        @Override
        public int write(ByteBuffer src) {
            return 0;
        }

        @Override
        public long write(ByteBuffer[] srcs, int offs, int len) {
            return 0;
        }

        @Override
        public int writeFinal(ByteBuffer src) {
            return 0;
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offs, int len) {
            return 0;
        }

        @Override
        public void terminateWrites() {
        }

        @Override
        public boolean isWriteShutdown() {
            return false;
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
        }

        @Override
        public void awaitWritable(long time, TimeUnit timeUnit) {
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
            return true;
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }
    }
}
