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
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package io.undertow.io;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.ServerConnection;
import io.undertow.util.HeaderMap;
import io.undertow.util.Headers;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.xnio.ChannelListener;
import org.xnio.channels.StreamSourceChannel;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import static org.easymock.EasyMock.anyObject;
import static org.easymock.EasyMock.expect;
import static org.easymock.EasyMock.expectLastCall;
import static org.easymock.EasyMock.getCurrentArguments;
import static org.easymock.EasyMock.mock;
import static org.easymock.EasyMock.niceMock;
import static org.easymock.EasyMock.replay;
import static org.mockito.Mockito.when;
import static org.easymock.EasyMock.verify;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AsyncReceiverImplReceiveFullBytesTests {

    private StreamSourceChannel channel;
    private ServerConnection connection;
    private TestByteBufferPool byteBufferPool;
    private HttpServerExchange exchange;
    private HeaderMap requestHeaders;
    private boolean requestComplete;
    private int statusCode;
    private boolean ended;
    private AsyncReceiverImpl receiver;

    @BeforeEach
    void setUp() throws IOException {
        channel = mock(StreamSourceChannel.class);
        connection = niceMock(ServerConnection.class);
        byteBufferPool = new TestByteBufferPool(64);
        expect(connection.getByteBufferPool()).andReturn(byteBufferPool).anyTimes();
        replay(connection);

        requestHeaders = new HeaderMap();
        exchange = org.mockito.Mockito.mock(HttpServerExchange.class);
        when(exchange.getRequestChannel()).thenReturn(channel);
        when(exchange.getRequestHeaders()).thenReturn(requestHeaders);
        when(exchange.getConnection()).thenReturn(connection);
        when(exchange.isRequestComplete()).thenAnswer(invocation -> requestComplete);
        when(exchange.setStatusCode(org.mockito.ArgumentMatchers.anyInt())).thenAnswer(invocation -> {
            statusCode = invocation.getArgument(0);
            return exchange;
        });
        when(exchange.endExchange()).thenAnswer(invocation -> {
            ended = true;
            return exchange;
        });
        receiver = new AsyncReceiverImpl(exchange);
    }

    @Test
    void requestCompleteInvokesCallbackWithEmptyBodyWithoutReadingChannel() throws IOException {
        requestComplete = true;
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(1, callback.calls);
        assertSame(exchange, callback.exchange);
        assertSame(AsyncReceiverImpl.EMPTY_BYTE_ARRAY, callback.message);
        assertEquals(0, error.calls);
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void readsAllChunksAndInvokesCallbackWithCompleteBody() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "5");
        expectRead("hel");
        expectRead("lo");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(1, callback.calls);
        assertSame(exchange, callback.exchange);
        assertArrayEquals(bytes("hello"), callback.message);
        assertEquals(0, error.calls);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        assertEquals("5", requestHeaders.getFirst(Headers.CONTENT_LENGTH));
        verify(channel);
    }

    @Test
    void populatesContentLengthFromXContentLengthAfterBodyIsRead() throws IOException {
        requestHeaders.put(Headers.X_CONTENT_LENGTH, "5");
        expectRead("hello");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(1, callback.calls);
        assertArrayEquals(bytes("hello"), callback.message);
        assertEquals("5", requestHeaders.getFirst(Headers.CONTENT_LENGTH));
        assertEquals("5", requestHeaders.getFirst(Headers.X_CONTENT_LENGTH));
        assertEquals(0, error.calls);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void contentLengthLargerThanIntegerMaxValueInvokesRequestToLargeWithoutAllocating() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, Long.toString((long) Integer.MAX_VALUE + 1L));
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertSame(exchange, error.exchange);
        assertInstanceOf(Receiver.RequestToLargeException.class, error.error);
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void declaredContentLengthAboveMaxBufferSizeInvokesRequestToLargeWithoutReading() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "6");
        receiver.setMaxBufferSize(5);
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertInstanceOf(Receiver.RequestToLargeException.class, error.error);
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void contentLengthEqualToMaxBufferSizeIsAccepted() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "5");
        receiver.setMaxBufferSize(5);
        expectRead("hello");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(1, callback.calls);
        assertArrayEquals(bytes("hello"), callback.message);
        assertEquals(0, error.calls);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void bodyChunkThatExceedsMaxBufferSizeInvokesRequestToLarge() throws IOException {
        receiver.setMaxBufferSize(3);
        expectRead("four");
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertInstanceOf(Receiver.RequestToLargeException.class, error.error);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void ioExceptionFromSynchronousReadIsPassedToErrorCallback() throws IOException {
        IOException failure = new IOException("read failed");
        expect(channel.read(anyObject(ByteBuffer.class))).andThrow(failure).once();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertSame(exchange, error.exchange);
        assertSame(failure, error.error);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void nullCallbackIsRejectedEvenForACompleteRequest() throws IOException {
        requestComplete = true;
        replay(channel);

        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class,
                () -> receiver.receiveFullBytes(null, new RecordingErrorCallback()));

        assertTrue(exception.getMessage().contains("callback"));
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void secondCallAfterRequestBodyIsReadIsRejected() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "1");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);
        IllegalStateException exception = assertThrows(IllegalStateException.class,
                () -> receiver.receiveFullBytes(callback, error));

        assertEquals(1, callback.calls);
        assertTrue(exception.getMessage().contains("Request body already read"));
        verify(channel);
    }

    @Test
    void nullErrorCallbackUsesDefaultEndExchangeBehaviorForOversizedBody() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "2");
        receiver.setMaxBufferSize(1);
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();

        receiver.receiveFullBytes(callback, null);

        assertEquals(0, callback.calls);
        assertEquals(500, statusCode);
        assertTrue(ended);
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void invalidContentLengthIsReportedAsNumberFormatException() throws IOException {
        requestHeaders.put(Headers.CONTENT_LENGTH, "not-a-number");
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        assertThrows(NumberFormatException.class, () -> receiver.receiveFullBytes(callback, error));

        assertEquals(0, callback.calls);
        assertEquals(0, error.calls);
        assertEquals(0, byteBufferPool.allocatedCount());
        verify(channel);
    }

    @Test
    void zeroReadRegistersListenerAndCompletesWhenDataBecomesReadable() throws IOException {
        requestHeaders.put(Headers.X_CONTENT_LENGTH, "5");
        CapturingReadSetter readSetter = new CapturingReadSetter();
        expectZeroRead();
        expectReadSetter(readSetter);
        channel.resumeReads();
        expectLastCall().once();
        expectRead("hello");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);

        assertEquals(0, callback.calls);
        assertEquals(1, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        assertNotNull(readSetter.listener());

        readSetter.fire(channel);

        assertEquals(1, callback.calls);
        assertSame(exchange, callback.exchange);
        assertArrayEquals(bytes("hello"), callback.message);
        assertEquals("5", requestHeaders.getFirst(Headers.CONTENT_LENGTH));
        assertEquals(0, error.calls);
        assertEquals(2, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void asynchronousZeroReadLeavesCallbackPendingUntilLaterReadableEvent() throws IOException {
        CapturingReadSetter readSetter = new CapturingReadSetter();
        expectZeroRead();
        expectReadSetter(readSetter);
        channel.resumeReads();
        expectLastCall().once();
        expectZeroRead();
        expectRead("ab");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);
        readSetter.fire(channel);

        assertEquals(0, callback.calls);

        readSetter.fire(channel);

        assertEquals(1, callback.calls);
        assertArrayEquals(bytes("ab"), callback.message);
        assertEquals(0, error.calls);
        assertEquals(3, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void asynchronousIoExceptionIsDeliveredWrappedToErrorCallback() throws IOException {
        IOException failure = new IOException("async read failed");
        CapturingReadSetter readSetter = new CapturingReadSetter();
        expectZeroRead();
        expectReadSetter(readSetter);
        channel.resumeReads();
        expectLastCall().once();
        expect(channel.read(anyObject(ByteBuffer.class))).andThrow(failure).once();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);
        readSetter.fire(channel);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertSame(exchange, error.exchange);
        assertNotNull(error.error);
        assertSame(failure, error.error.getCause());
        assertEquals(2, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void asynchronousBodyExceedingMaxBufferSizeInvokesRequestToLarge() throws IOException {
        receiver.setMaxBufferSize(2);
        CapturingReadSetter readSetter = new CapturingReadSetter();
        expectZeroRead();
        expectReadSetter(readSetter);
        channel.resumeReads();
        expectLastCall().once();
        expectRead("abc");
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);
        readSetter.fire(channel);

        assertEquals(0, callback.calls);
        assertEquals(1, error.calls);
        assertInstanceOf(Receiver.RequestToLargeException.class, error.error);
        assertEquals(2, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    @Test
    void readListenerDoesNothingAfterAsynchronousCompletion() throws IOException {
        CapturingReadSetter readSetter = new CapturingReadSetter();
        expectZeroRead();
        expectReadSetter(readSetter);
        channel.resumeReads();
        expectLastCall().once();
        expectRead("ok");
        expectEndOfStream();
        replay(channel);

        RecordingFullBytesCallback callback = new RecordingFullBytesCallback();
        RecordingErrorCallback error = new RecordingErrorCallback();

        receiver.receiveFullBytes(callback, error);
        readSetter.fire(channel);

        assertEquals(1, callback.calls);
        assertEquals(2, byteBufferPool.allocatedCount());

        readSetter.fire(channel);

        assertEquals(1, callback.calls);
        assertEquals(0, error.calls);
        assertEquals(2, byteBufferPool.allocatedCount());
        assertTrue(byteBufferPool.allBuffersClosed());
        verify(channel);
    }

    private void expectRead(String value) throws IOException {
        expect(channel.read(anyObject(ByteBuffer.class))).andAnswer(() -> {
            ByteBuffer target = (ByteBuffer) getCurrentArguments()[0];
            byte[] bytes = bytes(value);
            target.put(bytes);
            return bytes.length;
        }).once();
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private void expectReadSetter(CapturingReadSetter setter) {
        expect(channel.getReadSetter()).andReturn((ChannelListener.Setter) setter).once();
    }

    private void expectZeroRead() throws IOException {
        expect(channel.read(anyObject(ByteBuffer.class))).andReturn(0).once();
    }

    private void expectEndOfStream() throws IOException {
        expect(channel.read(anyObject(ByteBuffer.class))).andReturn(-1).once();
    }

    private static byte[] bytes(String value) {
        return value.getBytes(StandardCharsets.ISO_8859_1);
    }

    private static final class TestByteBufferPool implements ByteBufferPool {

        private final int bufferSize;
        private final List<TestPooledByteBuffer> allocated = new ArrayList<>();

        private TestByteBufferPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            TestPooledByteBuffer buffer = new TestPooledByteBuffer(bufferSize);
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

        private int allocatedCount() {
            return allocated.size();
        }

        private boolean allBuffersClosed() {
            for (TestPooledByteBuffer buffer : allocated) {
                if (buffer.isOpen()) {
                    return false;
                }
            }
            return true;
        }
    }

    private static final class TestPooledByteBuffer implements PooledByteBuffer {

        private final ByteBuffer buffer;
        private boolean open = true;

        private TestPooledByteBuffer(int bufferSize) {
            buffer = ByteBuffer.allocate(bufferSize);
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            open = false;
        }

        @Override
        public boolean isOpen() {
            return open;
        }
    }

    private static final class CapturingReadSetter implements ChannelListener.Setter<StreamSourceChannel> {

        private ChannelListener<? super StreamSourceChannel> listener;

        @Override
        public void set(ChannelListener<? super StreamSourceChannel> listener) {
            this.listener = listener;
        }

        private ChannelListener<? super StreamSourceChannel> listener() {
            return listener;
        }

        @SuppressWarnings("unchecked")
        private void fire(StreamSourceChannel channel) {
            ((ChannelListener<StreamSourceChannel>) listener).handleEvent(channel);
        }
    }

    private static final class RecordingFullBytesCallback implements Receiver.FullBytesCallback {

        private int calls;
        private HttpServerExchange exchange;
        private byte[] message;

        @Override
        public void handle(HttpServerExchange exchange, byte[] message) {
            calls++;
            this.exchange = exchange;
            this.message = message;
        }
    }

    private static final class RecordingErrorCallback implements Receiver.ErrorCallback {

        private int calls;
        private HttpServerExchange exchange;
        private IOException error;

        @Override
        public void error(HttpServerExchange exchange, IOException e) {
            calls++;
            this.exchange = exchange;
            this.error = e;
        }
    }
}
