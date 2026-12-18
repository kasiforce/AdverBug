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
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package io.undertow.conduits;

import static java.nio.charset.StandardCharsets.US_ASCII;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.ClosedChannelException;
import java.nio.channels.FileChannel;
import java.util.concurrent.TimeUnit;

import io.undertow.connector.ByteBufferPool;
import io.undertow.server.DefaultByteBufferPool;
import io.undertow.util.AbstractAttachable;
import io.undertow.util.HeaderMap;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.xnio.XnioIoThread;
import org.xnio.XnioWorker;
import org.xnio.channels.StreamSourceChannel;
import org.xnio.conduits.StreamSinkConduit;
import org.xnio.conduits.WriteReadyHandler;

/**
 * Tests for {@link ChunkedStreamSinkConduit#doWrite(ByteBuffer[], int, int)}, exercised through
 * the public {@link ChunkedStreamSinkConduit#write(ByteBuffer[], int, int)} entry point.
 */
class ChunkedStreamSinkConduitDoWriteTests {

    private ByteBufferPool bufferPool;
    private RecordingSinkConduit next;
    private HeaderMap responseHeaders;

    @BeforeEach
    void setUp() {
        bufferPool = new DefaultByteBufferPool(false, 1024);
        next = new RecordingSinkConduit();
        responseHeaders = new HeaderMap();
    }

    @AfterEach
    void tearDown() {
        bufferPool.close();
    }

    private ChunkedStreamSinkConduit createConduit(boolean passClose) {
        return new ChunkedStreamSinkConduit(next, bufferPool, false, passClose, responseHeaders, null,
                new AbstractAttachable() {
                });
    }

    @Test
    void writeSingleBufferProducesOneChunk() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("hello");

        long written = conduit.write(new ByteBuffer[]{source}, 0, 1);

        assertEquals(5L, written);
        assertFalse(source.hasRemaining(), "The source buffer should be fully consumed");
        assertEquals("05\r\nhello\r\n", next.text());
        assertEquals(1, next.writeCallCount());
        assertEquals(0, next.writeFinalCallCount());
    }

    @Test
    void writeMarksStreamAsHavingDataForTermination() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("hi");

        assertEquals(2L, conduit.write(new ByteBuffer[]{source}, 0, 1));
        conduit.terminateWrites();

        assertEquals("02\r\nhi\r\n0\r\n\r\n", next.text(),
                "A data write must cause terminateWrites to emit a terminating chunk");
    }

    @Test
    void writeHonorsOffsetAndLength() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer skippedBefore = ascii("skip");
        ByteBuffer first = ascii("ab");
        ByteBuffer second = ascii("cde");
        ByteBuffer skippedAfter = ascii("tail");

        long written = conduit.write(
                new ByteBuffer[]{skippedBefore, first, second, skippedAfter}, 1, 2);

        assertEquals(5L, written);
        assertEquals(4, skippedBefore.remaining(), "Buffers before the offset must not be touched");
        assertEquals(0, first.remaining());
        assertEquals(0, second.remaining());
        assertEquals(4, skippedAfter.remaining(), "Buffers after the range must not be touched");
        assertEquals("05\r\nabcde\r\n", next.text());
    }

    @Test
    void writeUsesLowercaseHexForChunkSize() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        String payload = "a".repeat(31);
        ByteBuffer source = ascii(payload);

        long written = conduit.write(new ByteBuffer[]{source}, 0, 1);

        assertEquals(31L, written);
        assertFalse(source.hasRemaining());
        // 31 == 0x1f
        assertEquals("1f\r\n" + payload + "\r\n", next.text());
    }

    @Test
    void writePadsLargerHexChunkSizeToFourDigits() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        String payload = "b".repeat(300);
        ByteBuffer source = ascii(payload);

        long written = conduit.write(new ByteBuffer[]{source}, 0, 1);

        assertEquals(300L, written);
        assertFalse(source.hasRemaining());
        // 300 == 0x12c
        assertEquals("012c\r\n" + payload + "\r\n", next.text());
    }

    @Test
    void writeAllEmptyBuffersReturnsZeroWithoutCallingNext() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer ignored = ascii("ignored");
        ByteBuffer empty = ByteBuffer.allocate(0);

        long written = conduit.write(new ByteBuffer[]{ignored, empty}, 1, 1);

        assertEquals(0L, written);
        assertEquals(7, ignored.remaining());
        assertEquals(0, empty.remaining());
        assertEquals(0, next.writeCallCount(), "No bytes should be written for empty sources");
        assertEquals("", next.text());
    }

    @Test
    void writeZeroLengthReturnsZeroWithoutCallingNext() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("data");

        long written = conduit.write(new ByteBuffer[]{source}, 0, 0);

        assertEquals(0L, written);
        assertEquals(4, source.remaining());
        assertEquals(0, next.writeCallCount());
        assertEquals("", next.text());
    }

    @Test
    void writeAfterTerminateWritesThrowsClosedChannelException() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        conduit.terminateWrites();

        ByteBuffer source = ascii("x");

        assertThrows(ClosedChannelException.class,
                () -> conduit.write(new ByteBuffer[]{source}, 0, 1));
        assertEquals(1, source.remaining(), "Rejected write must not consume source bytes");
    }

    @Test
    void writeReturnsZeroWhenSinkAcceptsOnlyPartOfChunkHeader() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("x");

        next.setMaxWritePerCall(1);
        long firstAttempt = conduit.write(new ByteBuffer[]{source}, 0, 1);

        assertEquals(0L, firstAttempt, "No source bytes are reported until the chunk header is written");
        assertEquals(1, source.remaining());
        assertEquals("0", next.text());

        next.setMaxWritePerCall(Integer.MAX_VALUE);
        long secondAttempt = conduit.write(new ByteBuffer[]{source}, 0, 1);

        assertEquals(1L, secondAttempt);
        assertFalse(source.hasRemaining());
        assertEquals("01\r\nx\r\n", next.text());
    }

    @Test
    void writeContinuesExistingChunkAndStartsNewChunkAtBoundary() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer first = ascii("hello");

        // Accept the chunk header and only two payload bytes, leaving the chunk open.
        next.setMaxWritePerCall(6);
        assertEquals(2L, conduit.write(new ByteBuffer[]{first}, 0, 1));
        assertEquals(3, first.remaining());
        assertEquals("05\r\nhe", next.text());

        next.setMaxWritePerCall(Integer.MAX_VALUE);
        ByteBuffer second = ascii("0123456789");

        // Only the three bytes still belonging to the open chunk may be consumed.
        assertEquals(3L, conduit.write(new ByteBuffer[]{second}, 0, 1));
        assertEquals(3, second.position());
        assertEquals(10, second.limit(), "The limit temporarily applied for the chunk must be restored");
        assertEquals(7, second.remaining());
        assertEquals("05\r\nhe012\r\n", next.text());

        // The remaining bytes start a brand new chunk.
        assertEquals(7L, conduit.write(new ByteBuffer[]{second}, 0, 1));
        assertFalse(second.hasRemaining());
        assertEquals("05\r\nhe012\r\n07\r\n3456789\r\n", next.text());
    }

    @Test
    void writeWithChunkRoomWritesDirectlyToNextWithoutNewHeader() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer first = ascii("0123456789");

        // Accept the chunk header and two payload bytes; the trailing CRLF stays pending.
        next.setMaxWritePerCall(6);
        assertEquals(2L, conduit.write(new ByteBuffer[]{first}, 0, 1));
        assertEquals(8, first.remaining());
        assertEquals("0a\r\n01", next.text());

        next.setMaxWritePerCall(Integer.MAX_VALUE);
        ByteBuffer second = ascii("abc");

        // This finishes the pending CRLF while still leaving room in the open chunk.
        assertEquals(3L, conduit.write(new ByteBuffer[]{second}, 0, 1));
        assertFalse(second.hasRemaining());
        assertEquals("0a\r\n01abc\r\n", next.text());

        // With no header or CRLF pending, the source is handed straight to the next conduit.
        ByteBuffer third = ascii("xy");
        assertEquals(2L, conduit.write(new ByteBuffer[]{third}, 0, 1));
        assertFalse(third.hasRemaining());
        assertEquals("0a\r\n01abc\r\nxy", next.text());
    }

    @Test
    void writeThatOnlyFinishesTrailingCrlfReturnsZeroThenStartsNextChunk() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer first = ascii("hello");

        // Accept the chunk header and payload, but stop before the trailing CRLF.
        next.setMaxWritePerCall(9);
        assertEquals(5L, conduit.write(new ByteBuffer[]{first}, 0, 1));
        assertEquals("05\r\nhello", next.text());

        next.setMaxWritePerCall(Integer.MAX_VALUE);
        ByteBuffer second = ascii("hi");

        // This call can only flush the outstanding CRLF, so it reports no source progress.
        assertEquals(0L, conduit.write(new ByteBuffer[]{second}, 0, 1));
        assertEquals(2, second.remaining(), "The second source must remain untouched");
        assertEquals(2, second.limit());
        assertEquals(0, second.position());
        assertEquals("05\r\nhello\r\n", next.text());

        // Once the CRLF is out of the way a new chunk can start.
        assertEquals(2L, conduit.write(new ByteBuffer[]{second}, 0, 1));
        assertFalse(second.hasRemaining());
        assertEquals("05\r\nhello\r\n02\r\nhi\r\n", next.text());
    }

    @Test
    void arrayWriteCompletesPartiallyWrittenFinalChunk() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("hello");

        // writeFinal(ByteBuffer) seeds the pending last-chunk buffer and writes only part of the chunk.
        next.setMaxWritePerCall(5);
        assertEquals(1, conduit.writeFinal(source));
        assertEquals(4, source.remaining());
        assertEquals("05\r\nh", next.text());

        next.setMaxWritePerCall(Integer.MAX_VALUE);
        // The array write resumes the existing chunk; it must not consume the final chunk yet.
        assertEquals(4L, conduit.write(new ByteBuffer[]{source}, 0, 1));
        assertFalse(source.hasRemaining());
        assertEquals("05\r\nhello\r\n", next.text());
        assertEquals(0, next.writeFinalCallCount(),
                "Completing a data chunk must not be treated as the final write");
    }

    @Test
    void arrayWriteEmitsPendingFinalChunkAndShutsWritesDown() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(false);
        ByteBuffer source = ascii("hello");

        next.setMaxWritePerCall(5);
        assertEquals(1, conduit.writeFinal(source));
        next.setMaxWritePerCall(Integer.MAX_VALUE);
        assertEquals(4L, conduit.write(new ByteBuffer[]{source}, 0, 1));

        ByteBuffer tail = ascii("z");
        assertEquals(1L, conduit.write(new ByteBuffer[]{tail}, 0, 1));

        assertFalse(tail.hasRemaining());
        assertEquals("05\r\nhello\r\n01\r\nz\r\n0\r\n\r\n", next.text());
        assertEquals(0, next.writeFinalCallCount());

        assertThrows(ClosedChannelException.class,
                () -> conduit.write(new ByteBuffer[]{ascii("later")}, 0, 1));
    }

    @Test
    void arrayWriteEmitsPendingFinalChunkWhenPassCloseEnabled() throws IOException {
        ChunkedStreamSinkConduit conduit = createConduit(true);
        ByteBuffer source = ascii("hello");

        next.setMaxWritePerCall(5);
        assertEquals(1, conduit.writeFinal(source));
        next.setMaxWritePerCall(Integer.MAX_VALUE);
        assertEquals(4L, conduit.write(new ByteBuffer[]{source}, 0, 1));

        ByteBuffer tail = ascii("z");
        assertEquals(1L, conduit.write(new ByteBuffer[]{tail}, 0, 1));

        assertEquals("05\r\nhello\r\n01\r\nz\r\n0\r\n\r\n", next.text());

        assertThrows(ClosedChannelException.class,
                () -> conduit.write(new ByteBuffer[]{ascii("later")}, 0, 1));
    }

    private static ByteBuffer ascii(String value) {
        return ByteBuffer.wrap(value.getBytes(US_ASCII));
    }

    /**
     * In-memory sink conduit that records everything written to it and can limit how many bytes
     * a single write call accepts.
     */
    private static final class RecordingSinkConduit implements StreamSinkConduit {

        private final ByteArrayOutputStream captured = new ByteArrayOutputStream();
        private int maxWritePerCall = Integer.MAX_VALUE;
        private int writeCallCount;
        private int writeFinalCallCount;
        private boolean writeShutdown;

        void setMaxWritePerCall(int maxWritePerCall) {
            this.maxWritePerCall = maxWritePerCall;
        }

        int writeCallCount() {
            return writeCallCount;
        }

        int writeFinalCallCount() {
            return writeFinalCallCount;
        }

        String text() {
            return new String(captured.toByteArray(), US_ASCII);
        }

        private int drain(ByteBuffer[] buffers, int offset, int length) {
            int budget = maxWritePerCall;
            int total = 0;
            for (int i = 0; i < length && budget > 0; i++) {
                ByteBuffer buffer = buffers[offset + i];
                int count = Math.min(buffer.remaining(), budget);
                if (count > 0) {
                    byte[] bytes = new byte[count];
                    buffer.get(bytes);
                    captured.write(bytes, 0, count);
                    budget -= count;
                    total += count;
                }
            }
            return total;
        }

        @Override
        public long transferFrom(FileChannel src, long position, long count) throws IOException {
            throw new UnsupportedOperationException();
        }

        @Override
        public long transferFrom(StreamSourceChannel source, long count, ByteBuffer throughBuffer)
                throws IOException {
            throw new UnsupportedOperationException();
        }

        @Override
        public int write(ByteBuffer src) throws IOException {
            writeCallCount++;
            return drain(new ByteBuffer[]{src}, 0, 1);
        }

        @Override
        public long write(ByteBuffer[] srcs, int offset, int length) throws IOException {
            writeCallCount++;
            return drain(srcs, offset, length);
        }

        @Override
        public int writeFinal(ByteBuffer src) throws IOException {
            writeFinalCallCount++;
            return drain(new ByteBuffer[]{src}, 0, 1);
        }

        @Override
        public long writeFinal(ByteBuffer[] srcs, int offset, int length) throws IOException {
            writeFinalCallCount++;
            return drain(srcs, offset, length);
        }

        @Override
        public void terminateWrites() throws IOException {
            writeShutdown = true;
        }

        @Override
        public boolean isWriteShutdown() {
            return writeShutdown;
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
        public void awaitWritable() throws IOException {
        }

        @Override
        public void awaitWritable(long time, TimeUnit timeUnit) throws IOException {
        }

        @Override
        public XnioIoThread getWriteThread() {
            return null;
        }

        @Override
        public void setWriteReadyHandler(WriteReadyHandler handler) {
        }

        @Override
        public void truncateWrites() throws IOException {
        }

        @Override
        public boolean flush() throws IOException {
            return true;
        }

        @Override
        public XnioWorker getWorker() {
            return null;
        }
    }
}
