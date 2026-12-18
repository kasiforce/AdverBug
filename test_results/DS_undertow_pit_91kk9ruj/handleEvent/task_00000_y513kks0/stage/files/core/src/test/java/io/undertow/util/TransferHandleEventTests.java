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

package io.undertow.util;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import org.junit.jupiter.api.Test;
import org.xnio.ChannelExceptionHandler;
import org.xnio.ChannelListener;
import org.xnio.Option;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.channels.StreamSourceChannel;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.Channel;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Behavioural tests for {@link Transfer.TransferListener#handleEvent(Channel)}. The listener is always obtained
 * through the public {@link Transfer#initiateTransfer} entry point, exactly as production code obtains it, and it
 * is then driven with write/read notifications against in-memory channel fakes.
 */
public class TransferHandleEventTests {

    private static byte[] bytes(String value) {
        return value.getBytes(StandardCharsets.UTF_8);
    }

    // ------------------------------------------------------------------
    // Test harness and fakes
    // ------------------------------------------------------------------

    static final class RecordingSetter<T extends Channel> implements ChannelListener.Setter<T> {
        ChannelListener<? super T> listener;
        int setCalls;

        @Override
        public void set(ChannelListener<? super T> listener) {
            this.listener = listener;
            this.setCalls++;
        }
    }

    static final class RecordingExceptionHandler implements ChannelExceptionHandler<Channel> {
        int calls;
        Channel channel;
        IOException exception;

        @Override
        public void handleException(Channel channel, IOException exception) {
            this.calls++;
            this.channel = channel;
            this.exception = exception;
        }

        void reset() {
            calls = 0;
            channel = null;
            exception = null;
        }
    }

    static final class CountingListener implements ChannelListener<Channel> {
        int calls;

        @Override
        public void handleEvent(Channel channel) {
            calls++;
        }
    }

    static final class RecordingPooledBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        int closeCount;
        private boolean open = true;

        RecordingPooledBuffer(int capacity) {
            this.buffer = ByteBuffer.allocate(capacity);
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
    }

    static final class RecordingPool implements ByteBufferPool {
        private final int bufferSize;
        final List<RecordingPooledBuffer> allocated = new ArrayList<>();
        int allocateCount;
        int closeCount;

        RecordingPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            allocateCount++;
            RecordingPooledBuffer buffer = new RecordingPooledBuffer(bufferSize);
            allocated.add(buffer);
            return buffer;
        }

        @Override
        public ByteBufferPool getArrayBackedPool() {
            return this;
        }

        @Override
        public void close() {
            closeCount++;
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

    static final class FakeSourceChannel implements StreamSourceChannel {
        final RecordingSetter<StreamSourceChannel> readSetter = new RecordingSetter<>();
        final RecordingSetter<StreamSourceChannel> closeSetter = new RecordingSetter<>();

        byte[] data = new byte[0];
        int position;
        boolean blockReads;
        IOException readFailure;

        int readCalls;
        int resumeReadsCalls;
        int suspendReadsCalls;
        int wakeupReadsCalls;
        boolean readResumed;
        boolean closed;

        void resetCounters() {
            readCalls = 0;
            resumeReadsCalls = 0;
            suspendReadsCalls = 0;
            wakeupReadsCalls = 0;
        }

        @Override
        public int read(ByteBuffer dst) throws IOException {
            readCalls++;
            if (readFailure != null) {
                throw readFailure;
            }
            if (blockReads) {
                return 0;
            }
            if (position >= data.length) {
                return -1;
            }
            int count = Math.min(dst.remaining(), data.length - position);
            dst.put(data, position, count);
            position += count;
            return count;
        }

        @Override
        public long read(ByteBuffer[] dsts, int offset, int length) {
            return 0;
        }

        @Override
        public long read(ByteBuffer[] dsts) {
            return 0;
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
        public ChannelListener.Setter<? extends StreamSourceChannel> getReadSetter() {
            return readSetter;
        }

        @Override
        public ChannelListener.Setter<? extends StreamSourceChannel> getCloseSetter() {
            return closeSetter;
        }

        @Override
        public void suspendReads() {
            suspendReadsCalls++;
            readResumed = false;
        }

        @Override
        public void resumeReads() {
            resumeReadsCalls++;
            readResumed = true;
        }

        @Override
        public boolean isReadResumed() {
            return readResumed;
        }

        @Override
        public void wakeupReads() {
            wakeupReadsCalls++;
        }

        @Override
        public void shutdownReads() {
            closed = true;
        }

        @Override
        public void awaitReadable() {
        }

        @Override
        public void awaitReadable(long time, java.util.concurrent.TimeUnit unit) {
        }

        @Override
        public XnioIoThread getReadThread() {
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
        public void close() {
            closed = true;
        }

        @Override
        public boolean isOpen() {
            return !closed;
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
            return value;
        }
    }

    static final class FakeSinkChannel implements StreamSinkChannel {
        final RecordingSetter<StreamSinkChannel> writeSetter = new RecordingSetter<>();
        final RecordingSetter<StreamSinkChannel> closeSetter = new RecordingSetter<>();
        final ByteArrayOutputStream received = new ByteArrayOutputStream();

        boolean blockWrites;
        IOException writeFailure;

        int writeCalls;
        int resumeWritesCalls;
        int suspendWritesCalls;
        int wakeupWritesCalls;
        boolean writeResumed;
        boolean closed;

        String receivedAsString() {
            return new String(received.toByteArray(), StandardCharsets.UTF_8);
        }

        void resetCounters() {
            writeCalls = 0;
            resumeWritesCalls = 0;
            suspendWritesCalls = 0;
            wakeupWritesCalls = 0;
        }

        @Override
        public int write(ByteBuffer src) throws IOException {
            writeCalls++;
            if (writeFailure != null) {
                throw writeFailure;
            }
            if (blockWrites) {
                return 0;
            }
            int count = src.remaining();
            byte[] copy = new byte[count];
            src.get(copy);
            received.write(copy, 0, count);
            return count;
        }

        @Override
        public long write(ByteBuffer[] srcs, int offset, int length) {
            return 0;
        }

        @Override
        public long write(ByteBuffer[] srcs) {
            return 0;
        }

        @Override
        public int writeFinal(ByteBuffer src) throws IOException {
            return write(src);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offset, int length) {
            return 0;
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs) {
            return 0;
        }

        @Override
        public long transferFrom(FileChannel source, long position, long count) {
            return 0;
        }

        @Override
        public long transferFrom(StreamSourceChannel source, long count, ByteBuffer throughBuffer) {
            return 0;
        }

        @Override
        public ChannelListener.Setter<? extends StreamSinkChannel> getWriteSetter() {
            return writeSetter;
        }

        @Override
        public ChannelListener.Setter<? extends StreamSinkChannel> getCloseSetter() {
            return closeSetter;
        }

        @Override
        public void suspendWrites() {
            suspendWritesCalls++;
            writeResumed = false;
        }

        @Override
        public void resumeWrites() {
            resumeWritesCalls++;
            writeResumed = true;
        }

        @Override
        public boolean isWriteResumed() {
            return writeResumed;
        }

        @Override
        public void wakeupWrites() {
            wakeupWritesCalls++;
        }

        @Override
        public void shutdownWrites() {
            closed = true;
        }

        @Override
        public void awaitWritable() {
        }

        @Override
        public void awaitWritable(long time, java.util.concurrent.TimeUnit unit) {
        }

        @Override
        public XnioIoThread getWriteThread() {
            return null;
        }

        @Override
        public boolean flush() {
            return true;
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
        public void close() {
            closed = true;
        }

        @Override
        public boolean isOpen() {
            return !closed;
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
            return value;
        }
    }

    static final class Harness {
        final RecordingPool pool;
        final FakeSourceChannel source = new FakeSourceChannel();
        final FakeSinkChannel sink = new FakeSinkChannel();
        final CountingListener sourceListener = new CountingListener();
        final CountingListener sinkListener = new CountingListener();
        final RecordingExceptionHandler readHandler = new RecordingExceptionHandler();
        final RecordingExceptionHandler writeHandler = new RecordingExceptionHandler();
        ChannelListener<Channel> transferListener;

        Harness(int bufferSize) {
            this.pool = new RecordingPool(bufferSize);
        }

        void initiate() {
            Transfer.initiateTransfer(source, sink, sourceListener, sinkListener, readHandler, writeHandler, pool);
            captureListener();
        }

        void initiateWithoutCompletionListeners() {
            Transfer.initiateTransfer(source, sink, null, null, readHandler, writeHandler, pool);
            captureListener();
        }

        @SuppressWarnings("unchecked")
        private void captureListener() {
            ChannelListener<? super StreamSinkChannel> registered = sink.writeSetter.listener;
            assertNotNull(registered, "initiateTransfer must register its listener on the sink");
            transferListener = (ChannelListener<Channel>) registered;
        }

        void event(Channel channel) {
            assertNotNull(transferListener, "initiateTransfer must have been called first");
            transferListener.handleEvent(channel);
        }
    }

    // ------------------------------------------------------------------
    // Tests
    // ------------------------------------------------------------------

    @Test
    public void initiateWithBlockedSourceRegistersListenerAndResumesReads() {
        Harness h = new Harness(16);
        h.source.blockReads = true;

        h.initiate();

        assertNotNull(h.transferListener);
        assertSame(h.sink.writeSetter.listener, h.source.readSetter.listener,
                "the same transfer listener must observe read and write events");
        assertEquals(1, h.source.readSetter.setCalls);
        assertEquals(1, h.sink.writeSetter.setCalls);
        assertEquals(1, h.pool.allocateCount);
        assertEquals(1, h.pool.allocated.get(0).closeCount, "an empty transfer buffer must be released");
        assertEquals(0, h.sink.resumeWritesCalls, "writes must not be resumed when nothing is buffered");
        assertEquals(1, h.source.resumeReadsCalls);
        assertTrue(h.source.readResumed);
        assertEquals(0, h.sink.writeCalls);
    }

    @Test
    public void handleEventSuspendsBothChannelsWhenNoDataIsReadable() {
        Harness h = new Harness(8);
        h.source.blockReads = true;
        h.initiate();
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.source.readCalls);
        assertEquals(1, h.sink.suspendWritesCalls, "writes must be suspended when there is nothing to write");
        // The flipped buffer reports remaining() == 0, not capacity(), so the already resumed read side is left alone.
        assertEquals(0, h.source.suspendReadsCalls);
        assertTrue(h.source.readResumed, "reads stay resumed because the source may become readable again");
        assertEquals(0, h.sink.resumeWritesCalls);
        assertEquals(0, h.source.resumeReadsCalls);
        assertEquals(0, h.sink.writeCalls);
        assertEquals(2, h.pool.allocateCount, "a fresh buffer is allocated for the event");
        assertEquals(1, h.pool.allocated.get(1).closeCount, "the fresh empty buffer must be released");
    }

    @Test
    public void handleEventWritesBufferedDataAndSuspendsOnceSourceIsExhausted() {
        Harness h = new Harness(16);
        h.source.data = bytes("hello");
        h.sink.blockWrites = true;
        h.initiate();

        assertEquals(1, h.pool.allocateCount);
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);
        assertEquals(0, buffered.closeCount, "partially written data must keep the buffer alive");
        assertEquals("", h.sink.receivedAsString());

        h.sink.blockWrites = false;
        h.source.blockReads = true;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals("hello", h.sink.receivedAsString());
        assertEquals(1, h.source.readCalls);
        assertEquals(1, h.sink.suspendWritesCalls);
        assertEquals(0, h.source.suspendReadsCalls, "a flipped empty buffer is not reported as completely full");
        assertTrue(h.source.readResumed);
        assertEquals(0, h.sink.resumeWritesCalls);
        assertEquals(0, h.source.resumeReadsCalls);
        assertEquals(1, buffered.closeCount);
        assertEquals(1, h.pool.allocateCount, "the existing buffer must be reused");
    }

    @Test
    public void handleEventFromSourceNotificationCompactsBufferBeforeReading() {
        Harness h = new Harness(8);
        h.source.data = bytes("ab");
        h.sink.blockWrites = true;
        h.initiate();

        RecordingPooledBuffer buffered = h.pool.allocated.get(0);
        h.sink.blockWrites = false;
        h.source.data = bytes("abcd");
        h.source.position = 2;
        h.sink.resetCounters();

        h.event(h.source);

        assertEquals("abcd", h.sink.receivedAsString(),
                "data already buffered must be written before newly read data, in order");
        assertEquals(1, buffered.closeCount);
        assertEquals(1, h.source.wakeupReadsCalls);
        assertEquals(1, h.sink.wakeupWritesCalls);
    }

    @Test
    public void handleEventCompletesTransferAndNotifiesCompletionListenersOnEof() {
        Harness h = new Harness(16);
        h.source.data = bytes("hi");
        h.sink.blockWrites = true;
        h.initiate();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        h.sink.blockWrites = false;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals("hi", h.sink.receivedAsString());
        assertEquals(1, h.source.wakeupReadsCalls, "the source listener must be notified of completion");
        assertEquals(1, h.sink.wakeupWritesCalls, "the sink listener must be notified of completion");
        assertSame(h.sourceListener, h.source.readSetter.listener);
        assertSame(h.sinkListener, h.sink.writeSetter.listener);
        assertEquals(1, buffered.closeCount);
        assertEquals(0, h.source.suspendReadsCalls);
        assertEquals(0, h.sink.suspendWritesCalls);

        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.sink.suspendWritesCalls, "a completed transfer must suspend further write events");
        assertEquals(0, h.source.readCalls);
        assertEquals(0, h.sink.writeCalls);
        assertEquals(1, h.pool.allocateCount, "no buffer may be allocated after completion");

        h.event(h.source);

        assertEquals(1, h.source.suspendReadsCalls, "a completed transfer must suspend further read events");
        assertEquals(0, h.source.readCalls);
        assertEquals(1, h.pool.allocateCount);
    }

    @Test
    public void handleEventReportsWriteFailureToWriteExceptionHandlerAndStops() {
        Harness h = new Harness(16);
        h.source.data = bytes("x");
        h.sink.blockWrites = true;
        h.initiate();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        IOException failure = new IOException("sink is broken");
        h.sink.writeFailure = failure;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.writeHandler.calls);
        assertSame(failure, h.writeHandler.exception);
        assertSame(h.sink, h.writeHandler.channel);
        assertEquals(0, h.readHandler.calls);
        assertEquals(1, buffered.closeCount, "the transfer buffer must be released on a write failure");
        assertEquals(0, h.source.readCalls, "no read must be attempted after a write failure");
        assertEquals("", h.sink.receivedAsString());

        h.source.resetCounters();
        h.sink.resetCounters();
        h.readHandler.reset();
        h.writeHandler.reset();

        h.event(h.sink);

        assertEquals(1, h.sink.suspendWritesCalls, "a failed transfer must suspend write events");
        assertEquals(0, h.sink.writeCalls);
        assertEquals(0, h.writeHandler.calls);
        assertEquals(1, h.pool.allocateCount, "no buffer may be allocated after a failure");
    }

    @Test
    public void handleEventReportsReadFailureToReadExceptionHandlerAndStops() {
        Harness h = new Harness(16);
        h.source.data = bytes("z");
        h.sink.blockWrites = true;
        h.initiate();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        IOException failure = new IOException("source is broken");
        h.sink.blockWrites = false;
        h.source.readFailure = failure;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.readHandler.calls);
        assertSame(failure, h.readHandler.exception);
        assertSame(h.source, h.readHandler.channel);
        assertEquals(0, h.writeHandler.calls);
        assertEquals(1, buffered.closeCount, "the transfer buffer must be released on a read failure");
        assertEquals("z", h.sink.receivedAsString(), "already buffered data is flushed before the failure is reported");

        h.source.resetCounters();
        h.sink.resetCounters();
        h.readHandler.reset();
        h.writeHandler.reset();

        h.event(h.source);

        assertEquals(1, h.source.suspendReadsCalls, "a failed transfer must suspend read events");
        assertEquals(0, h.source.readCalls);
        assertEquals(0, h.readHandler.calls);
        assertEquals(1, h.pool.allocateCount, "no buffer may be allocated after a failure");
    }

    @Test
    public void handleEventResumesWriteAndReadWhenChannelsAreSuspended() {
        Harness h = new Harness(16);
        h.source.data = bytes("data");
        h.sink.blockWrites = true;
        h.initiate();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        h.sink.blockWrites = true;
        h.source.blockReads = true;
        h.sink.writeResumed = false;
        h.source.readResumed = false;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.sink.resumeWritesCalls, "buffered data must cause writes to be resumed");
        assertEquals(1, h.source.resumeReadsCalls, "an unsaturated buffer must cause reads to be resumed");
        assertEquals(0, buffered.closeCount, "unwritten data must be retained");
        assertEquals("", h.sink.receivedAsString());
    }

    @Test
    public void handleEventDoesNotResumeChannelsThatAreAlreadyResumed() {
        Harness h = new Harness(16);
        h.source.data = bytes("data");
        h.sink.blockWrites = true;
        h.initiate();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        h.source.blockReads = true;
        h.source.resetCounters();
        h.sink.resetCounters();
        assertTrue(h.sink.writeResumed);
        assertTrue(h.source.readResumed);

        h.event(h.sink);

        assertEquals(0, h.sink.resumeWritesCalls);
        assertEquals(0, h.source.resumeReadsCalls);
        assertEquals(0, buffered.closeCount, "unwritten data must be retained");
    }

    @Test
    public void handleEventSuspendsReadsWhenBufferIsFull() {
        Harness h = new Harness(4);
        h.source.data = bytes("abcdef");
        h.sink.blockWrites = true;
        h.initiate();

        RecordingPooledBuffer buffered = h.pool.allocated.get(0);
        assertEquals(0, h.source.resumeReadsCalls, "reads must not be resumed while the buffer is full");
        h.source.blockReads = true;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals(1, h.source.suspendReadsCalls, "a completely full buffer must suspend reads");
        assertEquals(0, h.sink.resumeWritesCalls, "already resumed writes must not be resumed again");
        assertEquals(0, buffered.closeCount, "the full buffer must be retained");
        assertEquals("", h.sink.receivedAsString());
    }

    @Test
    public void handleEventAllocatesBufferAndCompletesTransferInSinglePass() {
        Harness h = new Harness(16);
        h.source.blockReads = true;
        h.initiate();

        h.source.blockReads = false;
        h.source.data = bytes("hello");
        h.sink.blockWrites = false;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals("hello", h.sink.receivedAsString());
        assertEquals(2, h.pool.allocateCount, "a buffer is allocated lazily for the event");
        assertEquals(1, h.pool.allocated.get(1).closeCount);
        assertEquals(1, h.source.wakeupReadsCalls);
        assertEquals(1, h.sink.wakeupWritesCalls);
        assertEquals(0, h.source.suspendReadsCalls);
        assertEquals(0, h.sink.suspendWritesCalls);
    }

    @Test
    public void handleEventSuspendsChannelsOnCompletionWhenNoCompletionListeners() {
        Harness h = new Harness(16);
        h.source.data = bytes("x");
        h.sink.blockWrites = true;
        h.initiateWithoutCompletionListeners();
        RecordingPooledBuffer buffered = h.pool.allocated.get(0);

        h.sink.blockWrites = false;
        h.source.resetCounters();
        h.sink.resetCounters();

        h.event(h.sink);

        assertEquals("x", h.sink.receivedAsString());
        assertEquals(1, h.source.suspendReadsCalls, "without a source listener reads are suspended on completion");
        assertEquals(1, h.sink.suspendWritesCalls, "without a sink listener writes are suspended on completion");
        assertEquals(0, h.source.wakeupReadsCalls);
        assertEquals(0, h.sink.wakeupWritesCalls);
        assertEquals(1, buffered.closeCount);
    }
}
