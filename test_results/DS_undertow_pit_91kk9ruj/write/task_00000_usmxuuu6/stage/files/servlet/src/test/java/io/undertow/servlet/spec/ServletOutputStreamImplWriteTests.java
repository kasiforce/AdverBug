/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2026 Red Hat, Inc., and individual contributors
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

package io.undertow.servlet.spec;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doNothing;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import jakarta.servlet.DispatcherType;
import jakarta.servlet.WriteListener;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.xnio.ChannelListener;
import org.xnio.Option;
import org.xnio.XnioExecutor;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.channels.StreamSourceChannel;

import io.undertow.server.HttpServerExchange;
import io.undertow.servlet.handlers.ServletRequestContext;
import io.undertow.util.HeaderMap;

/**
 * Behavioural tests for {@link ServletOutputStreamImpl#write(ByteBuffer[])}.
 */
class ServletOutputStreamImplWriteTests {

    private ServletRequestContext servletRequestContext;
    private HttpServletResponseImpl response;
    private HttpServletRequestImpl request;
    private HttpServerExchange exchange;
    private RecordingStreamSinkChannel channel;

    @BeforeEach
    void setUp() {
        servletRequestContext = mock(ServletRequestContext.class);
        response = mock(HttpServletResponseImpl.class);
        request = mock(HttpServletRequestImpl.class);
        exchange = mock(HttpServerExchange.class);
        channel = new RecordingStreamSinkChannel();

        when(servletRequestContext.getOriginalResponse()).thenReturn(response);
        when(servletRequestContext.getExchange()).thenReturn(exchange);
    }

    @Test
    void rejectsWriteWhenResponseIsTreatAsCommitted() {
        when(response.isTreatAsCommitted()).thenReturn(true);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 16);

        IOException exception = assertThrows(IOException.class,
                () -> stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("ignored")) }));

        assertEquals("UT010029: Stream is closed", exception.getMessage());
        assertEquals(0, channel.writeCalls);
        assertEquals(0, channel.size());
    }

    @Test
    void rejectsWriteAfterStreamHasBeenClosed() throws Exception {
        when(servletRequestContext.getOriginalRequest()).thenReturn(request);
        when(request.getDispatcherType()).thenReturn(DispatcherType.REQUEST);
        when(request.getMethod()).thenReturn("GET");
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getHeader(anyString())).thenReturn(null);
        when(exchange.getResponseHeaders()).thenReturn(new HeaderMap());
        when(exchange.getAttachment(any())).thenReturn(null);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 16);
        stream.close();

        IOException exception = assertThrows(IOException.class,
                () -> stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("late")) }));

        assertEquals("UT010029: Stream is closed", exception.getMessage());
        assertEquals(0, channel.writeCalls);
        assertEquals(0, channel.size());
    }

    @Test
    void emptyBuffersAreIgnoredWithoutTouchingTheResponseChannel() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 16);

        stream.write(new ByteBuffer[] { ByteBuffer.allocate(0), ByteBuffer.wrap(new byte[0]) });
        stream.write(new ByteBuffer[0]);

        verify(exchange, never()).getResponseChannel();
        assertEquals(0, channel.writeCalls);
        assertEquals(0, channel.size());
    }

    @Test
    void doesNotWriteBeyondRemainingContentLength() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(5L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 16);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("0123456789")) });

        assertEquals("01234", new String(channel.writtenBytes(), StandardCharsets.US_ASCII));
    }

    @Test
    void exactContentLengthIsWrittenDirectlyAsAGatheringWrite() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(5L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 16);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("he")), ByteBuffer.wrap(bytes("llo")) });

        assertArrayEquals(bytes("hello"), channel.writtenBytes());
        assertEquals(1, channel.gatherWriteCalls);
        verify(response).setContentFullyWritten();
    }

    @Test
    void buffersSmallWritesAndFlushesTheBufferTogetherWithTheNextWrite() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(-1L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 8);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("abc")) });
        assertEquals(0, channel.writeCalls);
        assertEquals(0, channel.size());

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("defghi")) });

        assertArrayEquals(bytes("abcdefghi"), channel.writtenBytes());
        assertEquals(1, channel.gatherWriteCalls);
    }

    @Test
    void writesDirectlyWhenBufferedWriteExactlyFillsTheBuffer() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(-1L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 4);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("1234")) });

        assertArrayEquals(bytes("1234"), channel.writtenBytes());
        assertEquals(1, channel.gatherWriteCalls);
    }

    @Test
    void marksResponseContentFullyWrittenWhenBufferedBytesReachContentLength() throws Exception {
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(5L);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 8);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("abc")) });
        assertEquals(0, channel.writeCalls);
        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("de")) });

        assertEquals(0, channel.writeCalls);
        verify(response).setContentFullyWritten();
        verify(exchange, never()).getResponseChannel();
    }

    @Test
    void asyncWriteBeforeWritePossibleIsRejected() {
        AsyncContextImpl asyncContext = mock(AsyncContextImpl.class);
        when(request.isAsyncStarted()).thenReturn(true);
        when(request.getAsyncContext()).thenReturn(asyncContext);
        when(servletRequestContext.getOriginalRequest()).thenReturn(request);
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(-1L);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 8);
        stream.setWriteListener(mock(WriteListener.class));

        IllegalStateException exception = assertThrows(IllegalStateException.class,
                () -> stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("x")) }));

        assertEquals("UT010035: Stream in async mode was not ready for IO operation", exception.getMessage());
        assertEquals(0, channel.writeCalls);
    }

    @Test
    void asyncWriteBuffersThenFlushesWhenTheBufferOverflows() throws Exception {
        AsyncFixture async = asyncWithWritePossible();
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(-1L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 8);
        stream.setWriteListener(async.listener);
        async.markWritePossible();

        assertTrue(stream.isReady());
        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("abc")) });
        assertEquals(0, channel.writeCalls);

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("defghi")) });

        assertArrayEquals(bytes("abcdefghi"), channel.writtenBytes());
        assertEquals(1, channel.gatherWriteCalls);
        assertTrue(async.onWritePossibleCalled.get());
        verify(async.servletContext, atLeastOnce()).invokeOnWritePossible(exchange, async.listener);
    }

    @Test
    void asyncWriteQueuesUnwrittenDataAndResumesAfterChannelBecomesWritable() throws Exception {
        AsyncFixture async = asyncWithWritePossible();
        when(response.isTreatAsCommitted()).thenReturn(false);
        when(response.getContentLength()).thenReturn(-1L);
        when(exchange.getResponseChannel()).thenReturn(channel);

        ServletOutputStreamImpl stream = new ServletOutputStreamImpl(servletRequestContext, 8);
        stream.setWriteListener(async.listener);
        async.markWritePossible();

        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("abc")) });
        channel.blockWrites = true;
        stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("defghi")) });

        assertFalse(stream.isReady());
        assertEquals(0, channel.size());
        assertTrue(channel.resumeWritesCalls > 0);
        assertThrows(IllegalStateException.class,
                () -> stream.write(new ByteBuffer[] { ByteBuffer.wrap(bytes("z")) }));

        channel.blockWrites = false;
        channel.fireWritePossible();

        assertEquals("abcdefghi", new String(channel.writtenBytes(), StandardCharsets.US_ASCII));
        assertTrue(stream.isReady());
    }

    private AsyncFixture asyncWithWritePossible() {
        AsyncContextImpl asyncContext = mock(AsyncContextImpl.class);
        ServletContextImpl servletContext = mock(ServletContextImpl.class);
        XnioIoThread ioThread = mock(XnioIoThread.class);
        WriteListener listener = mock(WriteListener.class);

        when(servletRequestContext.getOriginalRequest()).thenReturn(request);
        when(servletRequestContext.getCurrentServletContext()).thenReturn(servletContext);
        when(request.isAsyncStarted()).thenReturn(true);
        when(request.getAsyncContext()).thenReturn(asyncContext);
        when(exchange.getIoThread()).thenReturn(ioThread);
        when(asyncContext.isDispatched()).thenReturn(false);

        ArgumentCaptor<Runnable> asyncTask = ArgumentCaptor.forClass(Runnable.class);
        doNothing().when(asyncContext).addAsyncTask(asyncTask.capture());
        doAnswer(invocation -> {
            ((Runnable) invocation.getArgument(0)).run();
            return null;
        }).when(ioThread).execute(any(Runnable.class));

        AtomicBoolean onWritePossibleCalled = new AtomicBoolean();
        doAnswer(invocation -> {
            onWritePossibleCalled.set(true);
            return null;
        }).when(servletContext).invokeOnWritePossible(exchange, listener);

        return new AsyncFixture(servletContext, listener, asyncTask, onWritePossibleCalled);
    }

    private static byte[] bytes(String value) {
        return value.getBytes(java.nio.charset.StandardCharsets.US_ASCII);
    }

    private static final class AsyncFixture {
        private final ServletContextImpl servletContext;
        private final WriteListener listener;
        private final ArgumentCaptor<Runnable> asyncTask;
        private final AtomicBoolean onWritePossibleCalled;

        private AsyncFixture(ServletContextImpl servletContext, WriteListener listener,
                ArgumentCaptor<Runnable> asyncTask, AtomicBoolean onWritePossibleCalled) {
            this.servletContext = servletContext;
            this.listener = listener;
            this.asyncTask = asyncTask;
            this.onWritePossibleCalled = onWritePossibleCalled;
        }

        private void markWritePossible() {
            asyncTask.getValue().run();
        }
    }

    private static final class RecordingStreamSinkChannel implements StreamSinkChannel {

        private final ByteArrayOutputStream output = new ByteArrayOutputStream();
        private final ChannelListener.Setter<StreamSinkChannel> writeSetter = new ChannelListener.Setter<StreamSinkChannel>() {
            @Override
            public void set(ChannelListener<? super StreamSinkChannel> listener) {
                writeListener = listener;
            }
        };
        private final ChannelListener.Setter<StreamSinkChannel> closeSetter = new ChannelListener.Setter<StreamSinkChannel>() {
            @Override
            public void set(ChannelListener<? super StreamSinkChannel> listener) {
            }
        };
        private ChannelListener<? super StreamSinkChannel> writeListener;
        private boolean blockWrites;
        private boolean open = true;
        private boolean writeResumed;
        private boolean shutdownWrites;
        private int writeCalls;
        private int gatherWriteCalls;
        private int resumeWritesCalls;

        @Override
        public long transferFrom(FileChannel src, long position, long count) {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferFrom(StreamSourceChannel source, long count, ByteBuffer throughBuffer) {
            throw new UnsupportedOperationException();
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
        public int writeFinal(ByteBuffer src) {
            return write(src);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offset, int length) {
            return write(srcs, offset, length);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs) {
            return write(srcs, 0, srcs.length);
        }

        @Override
        public void suspendWrites() {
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
        }

        @Override
        public void shutdownWrites() {
            shutdownWrites = true;
        }

        @Override
        public void awaitWritable() {
        }

        @Override
        public void awaitWritable(long time, TimeUnit timeUnit) {
        }

        @Override
        public XnioExecutor getWriteThread() {
            return null;
        }

        @Override
        public boolean flush() {
            return true;
        }

        @Override
        public boolean isOpen() {
            return open;
        }

        @Override
        public void close() {
            open = false;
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

        @Override
        public int write(ByteBuffer src) {
            if (blockWrites) {
                return 0;
            }
            int count = src.remaining();
            byte[] data = new byte[count];
            src.get(data);
            output.write(data, 0, data.length);
            writeCalls++;
            return count;
        }

        @Override
        public long write(ByteBuffer[] srcs, int offset, int length) {
            gatherWriteCalls++;
            if (blockWrites) {
                writeCalls++;
                return 0;
            }
            long total = 0;
            for (int i = offset; i < offset + length; i++) {
                total += write(srcs[i]);
            }
            return total;
        }

        @Override
        public long write(ByteBuffer[] srcs) {
            return write(srcs, 0, srcs.length);
        }

        private void fireWritePossible() {
            if (writeListener != null) {
                writeListener.handleEvent(this);
            }
        }

        private byte[] writtenBytes() {
            return output.toByteArray();
        }

        private int size() {
            return output.size();
        }
    }
}
