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
package io.undertow.server.protocol.http;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

import io.undertow.connector.PooledByteBuffer;
import io.undertow.conduits.ReadDataStreamSourceConduit;
import io.undertow.server.DefaultByteBufferPool;
import io.undertow.server.HttpServerExchange;
import io.undertow.util.Headers;
import io.undertow.util.Methods;
import io.undertow.util.StatusCodes;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.xnio.ChannelPipe;
import org.xnio.IoUtils;
import org.xnio.OptionMap;
import org.xnio.Options;
import org.xnio.StreamConnection;
import org.xnio.Xnio;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.conduits.AbstractStreamSinkConduit;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.StreamSourceConduit;

@Timeout(15)
class HttpReadListenerExchangeCompleteTests {

    private static final Field REQUEST_STATE;

    static {
        try {
            REQUEST_STATE = HttpReadListener.class.getDeclaredField("requestState");
            REQUEST_STATE.setAccessible(true);
        } catch (ReflectiveOperationException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private XnioWorker worker;
    private XnioIoThread ioThread;
    private ChannelPipe<StreamConnection, StreamConnection> pipe;
    private StreamConnection channel;
    private DefaultByteBufferPool bufferPool;
    private HttpServerConnection connection;
    private HttpReadListener listener;
    private HttpServerExchange exchange;

    @BeforeEach
    void setUp() throws Exception {
        worker = Xnio.getInstance().createWorker(OptionMap.create(Options.WORKER_IO_THREADS, 1));
        ioThread = worker.getIoThread();
        pipe = ioThread.createFullDuplexPipeConnection();
        channel = pipe.getLeftSide();
        bufferPool = new DefaultByteBufferPool(false, 1024);
        connection = new HttpServerConnection(channel, bufferPool, ignored -> {
        }, OptionMap.EMPTY, 1024, null);
        listener = new HttpReadListener(connection, RequestParser.instance(OptionMap.EMPTY), null);
        exchange = new HttpServerExchange(connection, 1024);
        exchange.setRequestMethod(Methods.GET);
        exchange.setPersistent(true);
    }

    @AfterEach
    void tearDown() throws Exception {
        if (channel != null) {
            IoUtils.safeClose(channel);
        }
        if (pipe != null) {
            IoUtils.safeClose(pipe.getRightSide());
        }
        if (bufferPool != null) {
            bufferPool.close();
        }
        if (worker != null) {
            worker.shutdownNow();
            worker.awaitTermination(5, TimeUnit.SECONDS);
        }
    }

    @Test
    void persistentRequestInIoThreadInstallsListenerAndResumesReads() throws Exception {
        exchange.getRequestHeaders().put(Headers.TRANSFER_ENCODING, Headers.CHUNKED.toString());
        connection.setCurrentExchange(exchange);
        assertTrue(connection.isRequestTrailerFieldsSupported());

        runOnIoThread(() -> listener.exchangeComplete(exchange));

        assertSame(listener, channel.getSourceChannel().getReadListener());
        assertTrue(channel.getSourceChannel().isReadResumed());
        assertEquals(0, requestState());
        assertFalse(connection.isRequestTrailerFieldsSupported());
    }

    @Test
    void persistentRequestOffIoThreadClearsChannelAndResumesReadsAfterCas() throws Exception {
        StreamSourceConduit original = connection.getOriginalSourceConduit();
        channel.getSourceChannel().setConduit(new ReadDataStreamSourceConduit(original, connection));
        connection.setCurrentExchange(exchange);
        exchange.getRequestHeaders().put(Headers.TRANSFER_ENCODING, Headers.CHUNKED.toString());
        assertTrue(connection.isRequestTrailerFieldsSupported());
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertSame(original, channel.getSourceChannel().getConduit());
        assertSame(listener, channel.getSourceChannel().getReadListener());
        assertTrue(channel.getSourceChannel().isReadResumed());
        assertEquals(0, requestState());
        assertFalse(connection.isRequestTrailerFieldsSupported());
    }

    @Test
    void persistentRequestOffIoThreadClosesWhenSourceWasShutDown() throws Exception {
        channel.getSourceChannel().shutdownReads();
        assertTrue(connection.getOriginalSourceConduit().isReadShutdown());
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertFalse(channel.isOpen());
        assertFalse(channel.getSourceChannel().isReadResumed());
        assertFalse(channel.getSinkChannel().isWriteResumed());
    }

    @Test
    void persistentRequestOffIoThreadClosesWhenSinkWasShutDown() throws Exception {
        channel.getSinkChannel().shutdownWrites();
        assertTrue(connection.getOriginalSinkConduit().isWriteShutdown());
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertFalse(channel.isOpen());
        assertFalse(channel.getSourceChannel().isReadResumed());
        assertFalse(channel.getSinkChannel().isWriteResumed());
    }

    @Test
    void persistentRequestWithExtraBytesInIoThreadSchedulesHandler() throws Exception {
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);
        setRequestState(1);

        CountDownLatch scheduledTaskFinished = new CountDownLatch(1);
        runOnIoThread(() -> {
            listener.exchangeComplete(exchange);
            // The listener schedules itself on this same IO thread. Queue a marker behind it so
            // this test can wait until the scheduled work has run without blocking the IO thread.
            ioThread.execute(scheduledTaskFinished::countDown);
        });
        assertTrue(scheduledTaskFinished.await(5, TimeUnit.SECONDS), "Scheduled request handling did not finish");

        assertTrue(extraBytes.closed.get(), "The read listener should consume the buffered bytes");
        assertSame(listener, channel.getSourceChannel().getReadListener());
        assertTrue(channel.getSourceChannel().isReadResumed());
        assertEquals(0, requestState());
    }

    @Test
    void persistentRequestWithExtraBytesOffIoThreadSuspendsReadsAndDispatches() throws Exception {
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);
        RecordingExecutor dispatchExecutor = new RecordingExecutor();
        exchange.setDispatchExecutor(dispatchExecutor);
        connection.setCurrentExchange(exchange);
        exchange.getRequestHeaders().put(Headers.TRANSFER_ENCODING, Headers.CHUNKED.toString());
        assertTrue(connection.isRequestTrailerFieldsSupported());
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertFalse(channel.getSourceChannel().isReadResumed());
        assertEquals(1, dispatchExecutor.executions.get());
        assertSame(listener, dispatchExecutor.lastTask.get());
        assertEquals(0, requestState());
        assertFalse(connection.isRequestTrailerFieldsSupported());
        assertSame(extraBytes, connection.getExtraBytes());
    }

    @Test
    void persistentRequestWithExtraBytesClosesWhenWritesWereShutDown() throws Exception {
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);
        channel.getSinkChannel().shutdownWrites();
        assertTrue(connection.getOriginalSinkConduit().isWriteShutdown());
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertFalse(channel.isOpen());
        assertFalse(channel.getSourceChannel().isReadResumed());
        assertFalse(channel.getSinkChannel().isWriteResumed());
    }

    @Test
    void persistentRequestWithExtraBytesOffIoThreadFallsBackToConnectionWorker() throws Exception {
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);
        exchange.setDispatchExecutor(null);
        setRequestState(1);

        listener.exchangeComplete(exchange);

        awaitTrue(extraBytes.closed::get, "The connection worker did not run the scheduled handler");
        assertSame(listener, channel.getSourceChannel().getReadListener());
        assertTrue(channel.getSourceChannel().isReadResumed());
        assertEquals(0, requestState());
    }

    @Test
    void nonPersistentRequestCleansUpAndClosesConnection() throws Exception {
        exchange.setPersistent(false);
        pipe.getRightSide().close();

        listener.exchangeComplete(exchange);

        awaitTrue(() -> !channel.isOpen(), "Non-persistent connection was not closed");
        assertTrue(connection.getOriginalSinkConduit().isWriteShutdown());
        assertFalse(connection.isRequestTrailerFieldsSupported());
    }

    @Test
    void nonPersistentRequestClosesAndClearsExtraBytes() throws Exception {
        exchange.setPersistent(false);
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);

        listener.exchangeComplete(exchange);

        assertTrue(extraBytes.closed.get());
        assertNull(connection.getExtraBytes());
        assertTrue(connection.getOriginalSinkConduit().isWriteShutdown());
    }

    @Test
    void upgradeFlushesAndInvokesUpgradeListener() throws Exception {
        AtomicReference<StreamConnection> upgradedChannel = new AtomicReference<>();
        AtomicReference<HttpServerExchange> completedExchange = new AtomicReference<>();
        connection.setUpgradeListener((upgraded, completed) -> {
            upgradedChannel.set(upgraded);
            completedExchange.set(completed);
        });
        connection.setCurrentExchange(exchange);
        exchange.getRequestHeaders().put(Headers.TRANSFER_ENCODING, Headers.CHUNKED.toString());
        assertTrue(connection.isRequestTrailerFieldsSupported());
        exchange.setStatusCode(StatusCodes.SWITCHING_PROTOCOLS);
        assertTrue(exchange.isUpgrade());

        listener.exchangeComplete(exchange);

        assertSame(channel, upgradedChannel.get());
        assertSame(exchange, completedExchange.get());
        assertNull(channel.getSinkChannel().getWriteListener());
        assertFalse(connection.isRequestTrailerFieldsSupported());
    }

    @Test
    void handledConnectUsesUpgradeHandling() throws Exception {
        AtomicReference<StreamConnection> upgradedChannel = new AtomicReference<>();
        AtomicReference<HttpServerExchange> completedExchange = new AtomicReference<>();
        exchange.setRequestMethod(Methods.CONNECT);
        connection.setConnectListener((upgraded, completed) -> {
            upgradedChannel.set(upgraded);
            completedExchange.set(completed);
        });
        assertTrue(connection.isConnectHandled());
        assertFalse(exchange.isUpgrade());

        listener.exchangeComplete(exchange);

        assertSame(channel, upgradedChannel.get());
        assertSame(exchange, completedExchange.get());
    }

    @Test
    void unhandledConnectUsesNormalPersistentRequestHandling() throws Exception {
        exchange.setRequestMethod(Methods.CONNECT);
        setRequestState(1);

        listener.exchangeComplete(exchange);

        assertFalse(connection.isConnectHandled());
        assertNull(connection.getUpgradeListener());
        assertSame(listener, channel.getSourceChannel().getReadListener());
        assertTrue(channel.getSourceChannel().isReadResumed());
        assertEquals(0, requestState());
    }

    @Test
    void upgradeWithExtraBytesWrapsSourceConduit() throws Exception {
        TrackingPooledByteBuffer extraBytes = new TrackingPooledByteBuffer(new byte[] { 'G' });
        connection.setExtraBytes(extraBytes);
        AtomicBoolean upgraded = new AtomicBoolean();
        connection.setUpgradeListener((ignored, completed) -> upgraded.set(true));
        exchange.setStatusCode(StatusCodes.SWITCHING_PROTOCOLS);

        listener.exchangeComplete(exchange);

        assertTrue(upgraded.get());
        assertInstanceOf(ReadDataStreamSourceConduit.class, channel.getSourceChannel().getConduit());
        assertFalse(channel.getSourceChannel().getConduit() == connection.getOriginalSourceConduit());
    }

    @Test
    void upgradeRegistersWriteListenerWhenFlushIsIncomplete() throws Exception {
        setOriginalSinkConduit(connection, new NeverFlushingSinkConduit(connection.getOriginalSinkConduit()));
        AtomicBoolean upgraded = new AtomicBoolean();
        connection.setUpgradeListener((ignored, completed) -> upgraded.set(true));
        exchange.setStatusCode(StatusCodes.SWITCHING_PROTOCOLS);

        listener.exchangeComplete(exchange);

        assertFalse(upgraded.get(), "Upgrade must wait until all pending response data is flushed");
        assertNotNull(channel.getSinkChannel().getWriteListener());
        assertTrue(channel.getSinkChannel().isWriteResumed());
    }

    @Test
    void upgradeFlushIOExceptionClosesConnection() throws Exception {
        setOriginalSinkConduit(connection, new ThrowingFlushSinkConduit(connection.getOriginalSinkConduit()));
        AtomicBoolean upgraded = new AtomicBoolean();
        connection.setUpgradeListener((ignored, completed) -> upgraded.set(true));
        exchange.setStatusCode(StatusCodes.SWITCHING_PROTOCOLS);

        listener.exchangeComplete(exchange);

        assertFalse(upgraded.get());
        assertFalse(channel.isOpen());
    }

    @Test
    void upgradeListenerRuntimeExceptionClosesConnection() throws Exception {
        connection.setUpgradeListener((ignored, completed) -> {
            throw new IllegalStateException("upgrade failed");
        });
        exchange.setStatusCode(StatusCodes.SWITCHING_PROTOCOLS);

        listener.exchangeComplete(exchange);

        assertFalse(channel.isOpen());
    }

    private void runOnIoThread(ThrowingRunnable task) throws Exception {
        CountDownLatch completed = new CountDownLatch(1);
        AtomicReference<Throwable> failure = new AtomicReference<>();
        ioThread.execute(() -> {
            try {
                task.run();
            } catch (Throwable t) {
                failure.set(t);
            } finally {
                completed.countDown();
            }
        });
        assertTrue(completed.await(5, TimeUnit.SECONDS), "Timed out waiting for the IO-thread task");
        if (failure.get() != null) {
            throw new AssertionError("IO-thread task failed", failure.get());
        }
    }

    private int requestState() throws Exception {
        return REQUEST_STATE.getInt(listener);
    }

    private void setRequestState(int state) throws Exception {
        REQUEST_STATE.setInt(listener, state);
    }

    private static void setOriginalSinkConduit(HttpServerConnection connection, StreamSinkConduit conduit) throws Exception {
        Field field = connection.getClass().getSuperclass().getDeclaredField("originalSinkConduit");
        field.setAccessible(true);
        field.set(connection, conduit);
    }

    private static void awaitTrue(BooleanSupplier condition, String message) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!condition.getAsBoolean() && System.nanoTime() < deadline) {
            Thread.sleep(10);
        }
        assertTrue(condition.getAsBoolean(), message);
    }

    @FunctionalInterface
    private interface ThrowingRunnable {
        void run() throws Exception;
    }

    private static final class RecordingExecutor implements Executor {
        private final AtomicInteger executions = new AtomicInteger();
        private final AtomicReference<Runnable> lastTask = new AtomicReference<>();

        @Override
        public void execute(Runnable command) {
            executions.incrementAndGet();
            lastTask.set(command);
        }
    }

    private static final class TrackingPooledByteBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        private final AtomicBoolean closed = new AtomicBoolean();

        private TrackingPooledByteBuffer(byte[] data) {
            this.buffer = ByteBuffer.wrap(data);
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closed.set(true);
        }

        @Override
        public boolean isOpen() {
            return !closed.get();
        }
    }

    private static final class ThrowingFlushSinkConduit extends AbstractStreamSinkConduit<StreamSinkConduit> {
        private ThrowingFlushSinkConduit(StreamSinkConduit next) {
            super(next);
        }

        @Override
        public boolean flush() throws IOException {
            throw new IOException("flush failed");
        }
    }

    private static final class NeverFlushingSinkConduit extends AbstractStreamSinkConduit<StreamSinkConduit> {
        private NeverFlushingSinkConduit(StreamSinkConduit next) {
            super(next);
        }

        @Override
        public boolean flush() {
            return false;
        }
    }
}
