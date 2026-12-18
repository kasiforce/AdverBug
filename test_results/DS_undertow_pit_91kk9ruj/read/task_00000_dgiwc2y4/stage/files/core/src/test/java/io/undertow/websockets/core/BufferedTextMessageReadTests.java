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
package io.undertow.websockets.core;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Deque;
import java.util.List;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import org.junit.jupiter.api.Test;
import org.xnio.ChannelListener;

/**
 * Tests for the asynchronous {@link BufferedTextMessage#read(StreamSourceFrameChannel, WebSocketCallback)}
 * entry point.
 *
 * <p>The frame channel and the web socket channel are lightweight in-memory substitutes: the frame channel
 * serves scripted reads (data chunks, {@code 0} for "nothing available right now", {@code -1} for end of
 * message and {@link IOException} for failures) and the buffer pool records allocation/release of the
 * pooled byte buffers.</p>
 */
public class BufferedTextMessageReadTests {

    @Test
    public void freshMessageIsNotCompleteAndHasNoData() throws Exception {
        BufferedTextMessage message = new BufferedTextMessage(true);

        assertFalse(message.isComplete());
        assertEquals("", message.getData());
        // getData() clears the internal buffer, so a second call must not repeat the content
        assertEquals("", message.getData());
    }

    @Test
    public void readCompletesImmediatelyWhenChannelIsAlreadyAtEndOfMessage() throws Exception {
        Harness harness = new Harness(16).endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertSame(message, harness.callback.completedMessages.get(0));
        assertSame(harness.webSocketChannel, harness.callback.completedChannels.get(0));
        assertTrue(harness.callback.errors.isEmpty());
        // the pooled buffer must be released again, and no read listener is needed when the message is done
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
        assertEquals(1, harness.pool.closeCount(0), "the pooled buffer must be released exactly once");
        assertNull(harness.readSetter.listener);
        verify(harness.channel, times(1)).read(any(ByteBuffer.class));
        verify(harness.channel, never()).resumeReads();
        verify(harness.channel, never()).suspendReads();
        verify(harness.channel, never()).getReadSetter();
    }

    @Test
    public void readAccumulatesDataUntilEndOfMessage() throws Exception {
        Harness harness = new Harness(64).produce("Hello, ").produce("world!").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("Hello, world!", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertSame(message, harness.callback.completedMessages.get(0));
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
        verify(harness.channel, times(3)).read(any(ByteBuffer.class));
        // completion happens while reading, no listener registration is required on this path
        assertNull(harness.readSetter.listener);
    }

    @Test
    public void readHandlesMessageThatExactlyFillsTheReadBuffer() throws Exception {
        Harness harness = new Harness(4).produce("abcd").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("abcd", message.getData());
        // a full buffer alone must not complete the message, only the end of message does
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readAccumulatesMessageSpanningSeveralBuffers() throws Exception {
        Harness harness = new Harness(3).produce("abcdefgh").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("abcdefgh", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        // the same pooled buffer is reused for the whole read, and released at the end
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readReassemblesMultibyteCharactersSplitAcrossReads() throws Exception {
        byte[] payload = "a\u00e9".getBytes(StandardCharsets.UTF_8);
        assertEquals(3, payload.length);
        Harness harness = new Harness(2).produce(payload).endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("a\u00e9", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
    }

    @Test
    public void readRegistersReadListenerWithoutCompletingWhenNoDataIsAvailable() throws Exception {
        Harness harness = new Harness(8).noData();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        assertNotNull(harness.readSetter.listener);
        verify(harness.channel).resumeReads();
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readDeliversPartialDataIncrementallyWhenNotBufferingTheFullMessage() throws Exception {
        Harness harness = new Harness(4);
        harness.callback.recordData = true;
        harness.produce("abcd").produce("efgh").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(false);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        List<String> delivered = harness.callback.completedData;
        assertEquals(3, delivered.size(), "each full buffer and the final end-of-message are reported");
        assertEquals("abcd", delivered.get(0));
        assertEquals("efgh", delivered.get(1));
        assertEquals("", delivered.get(2));
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readKeepsRemainingDataBufferedUntilTheMessageCompletesInFullMessageMode() throws Exception {
        Harness harness = new Harness(64).produce("abc").noData();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertNotNull(harness.readSetter.listener);
        verify(harness.channel).resumeReads();
        // the data seen so far is already available to the caller
        assertEquals("abc", message.getData());
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readListenerCompletesTheMessageWhenTheRestArrives() throws Exception {
        Harness harness = new Harness(64).produce("abc").noData().produce("def").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);
        assertEquals("abc", message.getData());
        assertEquals(0, harness.callback.completedCount());

        harness.readSetter.handleEvent(harness.channel);

        assertTrue(message.isComplete());
        assertEquals("def", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertSame(message, harness.callback.completedMessages.get(0));
        assertSame(harness.webSocketChannel, harness.callback.completedChannels.get(0));
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(2, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
        verify(harness.channel, times(4)).read(any(ByteBuffer.class));
    }

    @Test
    public void readListenerIgnoresFurtherEventsOnceComplete() throws Exception {
        Harness harness = new Harness(8).produce("ab").noData().endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);
        assertNotNull(harness.readSetter.listener);
        assertEquals(1, harness.pool.allocationCount());

        harness.readSetter.handleEvent(harness.channel);
        assertTrue(message.isComplete());
        assertEquals(1, harness.callback.completedCount());
        assertEquals(2, harness.pool.allocationCount());

        // a second (spurious) event must be ignored: no additional reads, allocations or callbacks
        harness.readSetter.handleEvent(harness.channel);

        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(2, harness.pool.allocationCount());
        verify(harness.channel, times(3)).read(any(ByteBuffer.class));
    }

    @Test
    public void readListenerStopsWhenNoMoreDataIsAvailable() throws Exception {
        Harness harness = new Harness(8).noData().produce("ab").noData().produce("cd").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);
        assertNotNull(harness.readSetter.listener);

        harness.readSetter.handleEvent(harness.channel);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals("ab", message.getData());
        assertEquals(2, harness.pool.allocationCount());

        harness.readSetter.handleEvent(harness.channel);

        assertTrue(message.isComplete());
        assertEquals(1, harness.callback.completedCount());
        assertEquals("cd", message.getData());
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(3, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readListenerAccumulatesDataAcrossBufferBoundaries() throws Exception {
        Harness harness = new Harness(4).noData().produce("abcdef").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);
        assertNotNull(harness.readSetter.listener);

        harness.readSetter.handleEvent(harness.channel);

        assertTrue(message.isComplete());
        assertEquals("abcdef", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(2, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readReportsErrorWhenTheInitialReadFails() throws Exception {
        IOException failure = new IOException("read failed");
        Harness harness = new Harness(16).failWith(failure);
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals(1, harness.callback.errors.size());
        assertSame(failure, harness.callback.errors.get(0));
        assertSame(message, harness.callback.errorMessages.get(0));
        assertSame(harness.webSocketChannel, harness.callback.errorChannels.get(0));
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
        assertNull(harness.readSetter.listener);
        verify(harness.channel, never()).suspendReads();
    }

    @Test
    public void readReportsErrorAndSuspendsReadsWhenTheListenerReadFails() throws Exception {
        IOException failure = new IOException("later read failed");
        Harness harness = new Harness(16).produce("ab").noData().failWith(failure);
        BufferedTextMessage message = new BufferedTextMessage(true);

        message.read(harness.channel, harness.callback);
        assertNotNull(harness.readSetter.listener);
        assertEquals(1, harness.pool.allocationCount());

        harness.readSetter.handleEvent(harness.channel);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals(1, harness.callback.errors.size());
        assertSame(failure, harness.callback.errors.get(0));
        assertSame(message, harness.callback.errorMessages.get(0));
        verify(harness.channel).suspendReads();
        // the buffer allocated by the listener is released even on failure
        assertEquals(2, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readFailsAndClosesTheConnectionWhenTheMessageExceedsTheMaximumSize() throws Exception {
        Harness harness = new Harness(64).stubCloseFrameDelivery().produce("abcdefgh");
        BufferedTextMessage message = new BufferedTextMessage(4, true);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals(1, harness.callback.errors.size());
        Throwable failure = harness.callback.errors.get(0);
        assertTrue(failure instanceof IOException, "expected an IOException but got " + failure);
        assertTrue(failure.getMessage().contains("Message exceeded max message size"),
                "unexpected message: " + failure.getMessage());
        assertTrue(failure.getMessage().contains("4"),
                "the maximum size should be part of the message: " + failure.getMessage());
        assertSame(message, harness.callback.errorMessages.get(0));
        // a close frame with the "message too big" status must be sent to the peer
        verify(harness.webSocketChannel).send(WebSocketFrameType.CLOSE);
        verify(harness.webSocketChannel).setCloseCode(CloseMessage.MSG_TOO_BIG);
        verify(harness.webSocketChannel).setCloseReason(contains("Message exceeded max message size"));
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readChecksTheCumulativeSizeInsideTheListener() throws Exception {
        Harness harness = new Harness(64).stubCloseFrameDelivery().produce("abc").noData().produce("de");
        BufferedTextMessage message = new BufferedTextMessage(4, true);

        message.read(harness.channel, harness.callback);
        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals(0, harness.callback.errors.size());

        harness.readSetter.handleEvent(harness.channel);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertEquals(1, harness.callback.errors.size());
        Throwable failure = harness.callback.errors.get(0);
        assertTrue(failure instanceof IOException, "expected an IOException but got " + failure);
        assertTrue(failure.getMessage().contains("Message exceeded max message size"),
                "unexpected message: " + failure.getMessage());
        verify(harness.channel).suspendReads();
        verify(harness.webSocketChannel).setCloseCode(CloseMessage.MSG_TOO_BIG);
        assertEquals(2, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readAcceptsMessageOfExactlyTheMaximumSize() throws Exception {
        Harness harness = new Harness(64).produce("abcdefgh").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(8, true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("abcdefgh", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        verify(harness.webSocketChannel, never()).setCloseCode(anyInt());
    }

    @Test
    public void readAcceptsUnlimitedDataWhenMaxSizeIsDisabled() throws Exception {
        Harness harness = new Harness(4).produce("abcdefghij").endOfMessage();
        BufferedTextMessage message = new BufferedTextMessage(0, true);

        message.read(harness.channel, harness.callback);

        assertTrue(message.isComplete());
        assertEquals("abcdefghij", message.getData());
        assertEquals(1, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        verify(harness.webSocketChannel, never()).setCloseCode(anyInt());
    }

    @Test
    public void readDoesNotCompleteWhenNothingHasArrivedInPartialMode() throws Exception {
        Harness harness = new Harness(8).noData();
        BufferedTextMessage message = new BufferedTextMessage(false);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertTrue(harness.callback.errors.isEmpty());
        assertNotNull(harness.readSetter.listener);
        verify(harness.channel).resumeReads();
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readDeliversDataOnZeroReadWhenNotBufferingFullMessage() throws Exception {
        Harness harness = new Harness(8).produce("ab").noData();
        harness.callback.recordData = true;
        BufferedTextMessage message = new BufferedTextMessage(false);

        message.read(harness.channel, harness.callback);

        assertFalse(message.isComplete());
        assertEquals(1, harness.callback.completedCount());
        assertEquals("ab", harness.callback.completedData.get(0));
        assertNotNull(harness.readSetter.listener);
        verify(harness.channel).resumeReads();
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(1, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    @Test
    public void readListenerDeliversDataOnZeroReadWhenNotBufferingFullMessage() throws Exception {
        Harness harness = new Harness(8).noData().produce("ab").noData().produce("cd").endOfMessage();
        harness.callback.recordData = true;
        BufferedTextMessage message = new BufferedTextMessage(false);

        message.read(harness.channel, harness.callback);
        assertFalse(message.isComplete());
        assertEquals(0, harness.callback.completedCount());
        assertNotNull(harness.readSetter.listener);

        harness.readSetter.handleEvent(harness.channel);

        assertFalse(message.isComplete());
        assertEquals(1, harness.callback.completedCount());
        assertEquals("ab", harness.callback.completedData.get(0));

        harness.readSetter.handleEvent(harness.channel);

        assertTrue(message.isComplete());
        assertEquals(2, harness.callback.completedCount());
        assertEquals("cd", harness.callback.completedData.get(1));
        assertTrue(harness.callback.errors.isEmpty());
        assertEquals(3, harness.pool.allocationCount());
        assertTrue(harness.pool.allBuffersClosed());
    }

    /**
     * Scripted stand-in for the frame channel plus all collaborators the target touches.
     */
    private static final class Harness {

        final TrackingByteBufferPool pool;
        final StreamSourceFrameChannel channel;
        final WebSocketChannel webSocketChannel;
        final CapturingReadSetter readSetter = new CapturingReadSetter();
        final RecordingCallback callback = new RecordingCallback();

        private final Deque<Object> script = new ArrayDeque<>();

        Harness(int bufferSize) {
            this.pool = new TrackingByteBufferPool(bufferSize);
            this.channel = mock(StreamSourceFrameChannel.class);
            this.webSocketChannel = mock(WebSocketChannel.class);
            when(webSocketChannel.getBufferPool()).thenReturn(pool);
            when(channel.getWebSocketChannel()).thenReturn(webSocketChannel);
            doReturn(readSetter).when(channel).getReadSetter();
            try {
                when(channel.read(any(ByteBuffer.class))).thenAnswer(invocation -> scriptedRead(invocation.getArgument(0)));
            } catch (IOException e) {
                throw new AssertionError("could not stub StreamSourceFrameChannel#read", e);
            }
        }

        Harness produce(String text) {
            return produce(text.getBytes(StandardCharsets.UTF_8));
        }

        Harness produce(byte[] bytes) {
            script.addLast(bytes);
            return this;
        }

        Harness noData() {
            script.addLast(Integer.valueOf(0));
            return this;
        }

        Harness endOfMessage() {
            script.addLast(Integer.valueOf(-1));
            return this;
        }

        Harness failWith(IOException failure) {
            script.addLast(failure);
            return this;
        }

        Harness stubCloseFrameDelivery() {
            StreamSinkFrameChannel sink = mock(StreamSinkFrameChannel.class);
            try {
                when(webSocketChannel.send(any(WebSocketFrameType.class))).thenReturn(sink);
                when(sink.send(any(PooledByteBuffer.class))).thenReturn(true);
                when(sink.flush()).thenReturn(true);
            } catch (IOException e) {
                throw new AssertionError("could not stub close frame delivery", e);
            }
            return this;
        }

        private Integer scriptedRead(ByteBuffer destination) throws IOException {
            Object next = script.pollFirst();
            if (next == null) {
                throw new AssertionError("channel.read() was called more often than scripted");
            }
            if (next instanceof IOException) {
                throw (IOException) next;
            }
            if (next instanceof Integer) {
                return (Integer) next;
            }
            byte[] bytes = (byte[]) next;
            int amount = Math.min(bytes.length, destination.remaining());
            if (amount == 0) {
                throw new AssertionError("scripted chunk does not fit into the read buffer");
            }
            destination.put(bytes, 0, amount);
            if (amount < bytes.length) {
                script.addFirst(Arrays.copyOfRange(bytes, amount, bytes.length));
            }
            return Integer.valueOf(amount);
        }
    }

    private static final class CapturingReadSetter implements ChannelListener.Setter<StreamSourceFrameChannel> {

        private ChannelListener<? super StreamSourceFrameChannel> listener;

        @Override
        public void set(ChannelListener<? super StreamSourceFrameChannel> listener) {
            this.listener = listener;
        }

        void handleEvent(StreamSourceFrameChannel channel) {
            assertNotNull(listener, "no read listener has been registered");
            listener.handleEvent(channel);
        }
    }

    private static final class RecordingCallback implements WebSocketCallback<BufferedTextMessage> {

        final List<BufferedTextMessage> completedMessages = new ArrayList<>();
        final List<WebSocketChannel> completedChannels = new ArrayList<>();
        final List<String> completedData = new ArrayList<>();
        final List<Throwable> errors = new ArrayList<>();
        final List<BufferedTextMessage> errorMessages = new ArrayList<>();
        final List<WebSocketChannel> errorChannels = new ArrayList<>();
        boolean recordData;

        @Override
        public void complete(WebSocketChannel channel, BufferedTextMessage context) {
            completedMessages.add(context);
            completedChannels.add(channel);
            if (recordData) {
                completedData.add(context.getData());
            }
        }

        @Override
        public void onError(WebSocketChannel channel, BufferedTextMessage context, Throwable throwable) {
            errors.add(throwable);
            errorMessages.add(context);
            errorChannels.add(channel);
        }

        int completedCount() {
            return completedMessages.size();
        }
    }

    private static final class TrackingByteBufferPool implements ByteBufferPool {

        private final int bufferSize;
        private final List<TrackingPooledBuffer> allocated = Collections.synchronizedList(new ArrayList<>());

        TrackingByteBufferPool(int bufferSize) {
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

        int closeCount(int index) {
            return allocated.get(index).closeCount();
        }

        int allocationCount() {
            return allocated.size();
        }

        boolean allBuffersClosed() {
            for (TrackingPooledBuffer buffer : allocated) {
                if (buffer.isOpen()) {
                    return false;
                }
            }
            return true;
        }
    }

    private static final class TrackingPooledBuffer implements PooledByteBuffer {

        private final ByteBuffer buffer;
        private boolean open = true;
        private int closeCount;

        TrackingPooledBuffer(int size) {
            this.buffer = ByteBuffer.allocate(size);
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
}
