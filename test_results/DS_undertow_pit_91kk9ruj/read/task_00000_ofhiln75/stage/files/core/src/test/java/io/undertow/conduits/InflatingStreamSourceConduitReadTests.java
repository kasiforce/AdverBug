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
package io.undertow.conduits;

import static org.easymock.EasyMock.createNiceMock;
import static org.easymock.EasyMock.expect;
import static org.easymock.EasyMock.replay;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.ClosedChannelException;
import java.util.Arrays;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.DataFormatException;
import java.util.zip.Deflater;

import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.conduits.ReadReadyHandler;
import org.xnio.conduits.StreamSourceConduit;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.HttpServerExchange;
import io.undertow.server.ServerConnection;


@Tag("io.undertow.testutils.category.UnitTest")
class InflatingStreamSourceConduitReadTests {

    @Test
    void readInflatesRawDeflateInputAndReportsEndOfStream() throws IOException {
        byte[] expected = payload(2048);
        byte[] compressed = deflate(expected, true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(8192);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(compressed);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        ByteBuffer destination = ByteBuffer.allocate(expected.length + 32);
        assertEquals(expected.length, conduit.read(destination));
        destination.flip();
        assertArrayEquals(expected, bytes(destination));

        assertEquals(-1, conduit.read(ByteBuffer.allocate(1)));
        assertEquals(0, pool.getOpenBufferCount(), "all pooled buffers should be released after EOF");
    }

    @Test
    void readKeepsInflatedBytesBufferedWhenDestinationIsSmall() throws IOException {
        byte[] expected = payload(1024);
        byte[] compressed = deflate(expected, true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(4096);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(compressed);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        ByteArrayOutputStream actual = new ByteArrayOutputStream();
        ByteBuffer firstDestination = ByteBuffer.allocate(37);
        assertEquals(37, conduit.read(firstDestination));
        firstDestination.flip();
        actual.write(bytes(firstDestination));

        int bytesReadFromDelegateAfterFirstRead = delegate.getBytesRead();
        ByteBuffer secondDestination = ByteBuffer.allocate(101);
        assertEquals(101, conduit.read(secondDestination));
        secondDestination.flip();
        actual.write(bytes(secondDestination));

        assertEquals(bytesReadFromDelegateAfterFirstRead, delegate.getBytesRead(),
                "a buffered read must not consume more compressed input");
        assertEquals(1, pool.getOpenBufferCount(),
                "the buffered uncompressed data remains owned by the conduit");

        ByteBuffer remainder;
        int read;
        while ((read = conduit.read(remainder = ByteBuffer.allocate(53))) != -1) {
            assertTrue(read > 0 && read <= 53);
            remainder.flip();
            actual.write(bytes(remainder));
        }
        assertArrayEquals(expected, actual.toByteArray());
        assertEquals(0, pool.getOpenBufferCount(), "all pooled buffers should be released after EOF");
    }

    @Test
    void readReturnsZeroWhenTheDelegateTemporarilyHasNoData() throws IOException {
        byte[] expected = payload(300);
        byte[] compressed = deflate(expected, true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(2048);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(compressed);
        delegate.returnZeroOnce();
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        ByteBuffer destination = ByteBuffer.allocate(expected.length);
        assertEquals(0, conduit.read(destination));
        assertEquals(0, destination.position(), "a zero read must not change the destination");
        assertEquals(0, pool.getOpenBufferCount(), "the temporary compressed buffer must be released");

        assertEquals(expected.length, conduit.read(destination));
        destination.flip();
        assertArrayEquals(expected, bytes(destination));
        assertEquals(-1, conduit.read(ByteBuffer.allocate(1)));
    }

    @Test
    void readReturnsMinusOneForAValidEmptyCompressedStream() throws IOException {
        byte[] compressed = deflate(new byte[0], true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(256);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(
                exchange(pool), new StubStreamSourceConduit(compressed));

        ByteBuffer destination = ByteBuffer.allocate(16);
        assertEquals(-1, conduit.read(destination));
        assertEquals(0, destination.position());
        assertEquals(0, pool.getOpenBufferCount(), "all pooled buffers should be released");
    }

    @Test
    void readThrowsClosedChannelExceptionAfterReadsAreTerminated() throws IOException {
        byte[] compressed = deflate(payload(100), true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(1024);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(compressed);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        conduit.terminateReads();
        assertThrows(ClosedChannelException.class, () -> conduit.read(ByteBuffer.allocate(16)));
        assertEquals(0, pool.getAllocationCount(),
                "a shut-down conduit must fail before acquiring buffers");
    }

    @Test
    void readSupportsZlibWrappedInput() throws IOException {
        byte[] expected = payload(1500);
        byte[] compressed = deflate(expected, false);
        assertEquals(0x78, compressed[0] & 0xFF, "the generated input should have a zlib header");
        TrackingByteBufferPool pool = new TrackingByteBufferPool(4096);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(
                exchange(pool), new StubStreamSourceConduit(compressed));

        ByteBuffer destination = ByteBuffer.allocate(expected.length);
        assertEquals(expected.length, conduit.read(destination));
        destination.flip();
        assertArrayEquals(expected, bytes(destination));
        assertEquals(-1, conduit.read(ByteBuffer.allocate(1)));
    }

    @Test
    void readContinuesAcrossFragmentedCompressedInput() throws IOException {
        byte[] expected = payload(1024);
        byte[] compressed = deflate(expected, true);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(128);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(compressed);
        delegate.setMaximumReadSize(5);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        ByteArrayOutputStream actual = new ByteArrayOutputStream();
        ByteBuffer destination;
        int read;
        while ((read = conduit.read(destination = ByteBuffer.allocate(257))) != -1) {
            assertTrue(read > 0);
            destination.flip();
            actual.write(bytes(destination));
        }

        assertArrayEquals(expected, actual.toByteArray());
        assertTrue(delegate.getReadCalls() > 5, "compressed input should be consumed over several delegate reads");
        assertEquals(0, pool.getOpenBufferCount(), "all pooled buffers should be released after EOF");
    }

    @Test
    void readHandlesTrailingBytesAfterTheDeflateStream() throws IOException {
        byte[] expected = payload(1024);
        byte[] compressed = deflate(expected, true);
        byte[] withTrailer = Arrays.copyOf(compressed, compressed.length + 3);
        withTrailer[compressed.length] = 0x11;
        withTrailer[compressed.length + 1] = 0x22;
        withTrailer[compressed.length + 2] = 0x33;
        TrackingByteBufferPool pool = new TrackingByteBufferPool(2048);
        StubStreamSourceConduit delegate = new StubStreamSourceConduit(withTrailer);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(exchange(pool), delegate);

        ByteBuffer destination = ByteBuffer.allocate(expected.length);
        assertEquals(expected.length, conduit.read(destination));
        destination.flip();
        assertArrayEquals(expected, bytes(destination));

        assertEquals(-1, conduit.read(ByteBuffer.allocate(16)));
        assertEquals(0, pool.getOpenBufferCount(), "all pooled buffers should be released");
    }

    @Test
    void readWrapsMalformedCompressedInputInIOException() throws IOException {
        TrackingByteBufferPool pool = new TrackingByteBufferPool(256);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(
                exchange(pool), new StubStreamSourceConduit(new byte[] { 0x06, 0x00 }));

        IOException failure = assertThrows(IOException.class,
                () -> conduit.read(ByteBuffer.allocate(32)));
        assertInstanceOf(DataFormatException.class, failure.getCause());
        assertEquals(0, pool.getOpenBufferCount(), "buffers must be released when inflation fails");
    }

    @Test
    void readReportsAnUnexpectedEndForTruncatedCompressedInput() throws IOException {
        byte[] expected = payload(1024);
        byte[] compressed = deflate(expected, true);
        byte[] truncated = Arrays.copyOf(compressed, compressed.length - 1);
        TrackingByteBufferPool pool = new TrackingByteBufferPool(2048);
        InflatingStreamSourceConduit conduit = new InflatingStreamSourceConduit(
                exchange(pool), new StubStreamSourceConduit(truncated));

        IOException failure = assertThrows(IOException.class, () -> {
            int firstRead = conduit.read(ByteBuffer.allocate(expected.length));
            assertTrue(firstRead > 0, "the truncated stream should still produce the available data");
            conduit.read(ByteBuffer.allocate(32));
        });
        assertTrue(failure.getMessage().contains("Unexpected end of compressed input"));
        assertEquals(0, pool.getOpenBufferCount(), "buffers must be released after a truncated stream fails");
    }

    private static HttpServerExchange exchange(TrackingByteBufferPool pool) {
        ServerConnection connection = createNiceMock(ServerConnection.class);
        expect(connection.getByteBufferPool()).andReturn(pool).anyTimes();
        replay(connection);
        return new HttpServerExchange(connection);
    }

    private static byte[] payload(int size) {
        byte[] data = new byte[size];
        for (int i = 0; i < data.length; i++) {
            data[i] = (byte) ('a' + (i % 26));
        }
        return data;
    }

    private static byte[] deflate(byte[] input, boolean nowrap) {
        Deflater deflater = new Deflater(Deflater.DEFAULT_COMPRESSION, nowrap);
        try {
            deflater.setInput(input);
            deflater.finish();
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            byte[] buffer = new byte[64];
            while (!deflater.finished()) {
                int count = deflater.deflate(buffer);
                output.write(buffer, 0, count);
            }
            return output.toByteArray();
        } finally {
            deflater.end();
        }
    }

    private static byte[] bytes(ByteBuffer buffer) {
        byte[] result = new byte[buffer.remaining()];
        buffer.get(result);
        return result;
    }

    private static final class TrackingByteBufferPool implements ByteBufferPool {
        private final int bufferSize;
        private final AtomicInteger allocations = new AtomicInteger();
        private final AtomicInteger openBuffers = new AtomicInteger();

        private TrackingByteBufferPool(int bufferSize) {
            this.bufferSize = bufferSize;
        }

        @Override
        public PooledByteBuffer allocate() {
            allocations.incrementAndGet();
            openBuffers.incrementAndGet();
            return new TrackingPooledByteBuffer(ByteBuffer.allocate(bufferSize), this);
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

        int getAllocationCount() {
            return allocations.get();
        }

        int getOpenBufferCount() {
            return openBuffers.get();
        }

        void released() {
            openBuffers.decrementAndGet();
        }
    }

    private static final class TrackingPooledByteBuffer implements PooledByteBuffer {
        private final ByteBuffer buffer;
        private final TrackingByteBufferPool pool;
        private final AtomicBoolean open = new AtomicBoolean(true);

        private TrackingPooledByteBuffer(ByteBuffer buffer, TrackingByteBufferPool pool) {
            this.buffer = buffer;
            this.pool = pool;
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            if (open.compareAndSet(true, false)) {
                pool.released();
            }
        }

        @Override
        public boolean isOpen() {
            return open.get();
        }
    }

    private static final class StubStreamSourceConduit implements StreamSourceConduit {
        private final byte[] input;
        private int position;
        private int maximumReadSize = Integer.MAX_VALUE;
        private int zeroReadsRemaining;
        private int readCalls;
        private boolean readShutdown;

        private StubStreamSourceConduit(byte[] input) {
            this.input = input;
        }

        void setMaximumReadSize(int maximumReadSize) {
            this.maximumReadSize = maximumReadSize;
        }

        void returnZeroOnce() {
            zeroReadsRemaining++;
        }

        int getBytesRead() {
            return position;
        }

        int getReadCalls() {
            return readCalls;
        }

        @Override
        public int read(ByteBuffer destination) {
            readCalls++;
            if (readShutdown) {
                return -1;
            }
            if (zeroReadsRemaining > 0) {
                zeroReadsRemaining--;
                return 0;
            }
            if (position == input.length) {
                return -1;
            }
            int count = Math.min(Math.min(destination.remaining(), maximumReadSize), input.length - position);
            if (count == 0) {
                return 0;
            }
            destination.put(input, position, count);
            position += count;
            return count;
        }

        @Override
        public long read(ByteBuffer[] destinations, int offset, int length) {
            for (int i = offset; i < offset + length; i++) {
                if (destinations[i].hasRemaining()) {
                    return read(destinations[i]);
                }
            }
            return 0;
        }

        @Override
        public long transferTo(long position, long count, java.nio.channels.FileChannel target) {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferTo(long count, ByteBuffer throughBuffer, StreamSinkChannel target) {
            throw new UnsupportedOperationException();
        }

        @Override
        public void terminateReads() {
            readShutdown = true;
        }

        @Override
        public boolean isReadShutdown() {
            return readShutdown;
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
        public void awaitReadable(long time, java.util.concurrent.TimeUnit unit) {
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
