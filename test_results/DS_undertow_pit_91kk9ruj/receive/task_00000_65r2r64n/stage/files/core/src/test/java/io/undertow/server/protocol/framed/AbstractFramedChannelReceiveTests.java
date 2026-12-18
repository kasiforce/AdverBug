package io.undertow.server.protocol.framed;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.ByteBuffer;
import java.nio.channels.ClosedChannelException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Deque;
import java.util.List;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.conduits.IdleTimeoutConduit;
import io.undertow.server.DefaultByteBufferPool;
import io.undertow.util.ReferenceCountedPooled;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.xnio.ChannelListener;
import org.xnio.OptionMap;
import org.xnio.StreamConnection;
import org.xnio.channels.StreamSinkChannel;
import org.xnio.channels.StreamSourceChannel;
import org.xnio.conduits.ConduitStreamSinkChannel;
import org.xnio.conduits.ConduitStreamSourceChannel;

/**
 * Focused tests for {@link AbstractFramedChannel#receive()}. The surrounding XNIO connection is
 * replaced by deterministic mocks while the real framed-channel state machine is exercised.
 */
class AbstractFramedChannelReceiveTests {

    private Fixture fixture;

    @AfterEach
    void closeFixture() throws Exception {
        if (fixture != null) {
            fixture.close();
        }
    }

    @Test
    void receiveFreesBufferAndReturnsNullWhenNothingWasRead() throws Exception {
        fixture = fixture();
        fixture.reads.add(noData());

        assertNull(fixture.channel.receive());

        assertEquals(1, fixture.readInvocations);
        assertEquals(1, fixture.pool.allocated.size());
        assertFalse(fixture.pool.allocated.get(0).isOpen());
        assertNull(readData(fixture.channel));
    }

    @Test
    void receiveAtEofMarksDoneAndNextReceiveShutsDownReads() throws Exception {
        fixture = fixture();
        fixture.reads.add(eof());

        assertNull(fixture.channel.receive());
        assertEquals(1, fixture.channel.lastDataReadCount);
        assertNull(readData(fixture.channel));

        assertNull(fixture.channel.receive());

        assertEquals(1, fixture.readInvocations);
        verify(fixture.source, times(2)).suspendReads();
        verify(fixture.source).shutdownReads();
    }

    @Test
    void receiveClosesBufferedDataWhenReadSideWasAlreadyDone() throws Exception {
        fixture = fixtureWithInitialData(7, 8);
        PooledByteBuffer initial = fixture.pool.allocated.get(0);
        setField(fixture.channel, "readChannelDone", true);

        assertNull(fixture.channel.receive());

        assertFalse(initial.isOpen());
        assertNull(readData(fixture.channel));
        assertEquals(0, fixture.readInvocations);
        verify(fixture.source).shutdownReads();
    }

    @Test
    void receiveReturnsNullWhenBufferPoolCannotAllocate() throws Exception {
        DefaultByteBufferPool closedPool = new DefaultByteBufferPool(false, 128);
        closedPool.close();
        fixture = new Fixture(new TrackingPool(closedPool), null);

        assertNull(fixture.channel.receive());

        assertEquals(0, fixture.pool.allocated.size());
        assertEquals(0, fixture.readInvocations);
    }

    @Test
    void receiveParsesCompleteFrameAndReturnsCreatedChannel() throws Exception {
        fixture = fixture();
        RecordingSource created = new RecordingSource(fixture.channel);
        fixture.channel.channelsToCreate.add(created);
        fixture.channel.frameHeaders.add(frame(4));
        fixture.reads.add(data(1, 2, 3, 4));

        assertSame(created, fixture.channel.receive());

        assertArrayEquals(new byte[] { 1, 2, 3, 4 }, lastBytes(fixture.channel.parsedData));
        assertEquals(1, fixture.channel.createChannelCount);
        assertArrayEquals(new byte[] { 1, 2, 3, 4 }, lastPooledBytes(fixture.channel.createdFrameData));
        assertTrue(fixture.channel.createdFrameData.get(0).isOpen());
    }

    @Test
    void receiveRetainsAndCompactsPartialFrameBetweenReads() throws Exception {
        fixture = fixture();
        RecordingSource created = new RecordingSource(fixture.channel);
        fixture.channel.channelsToCreate.add(created);
        fixture.channel.returnNullOnNextParse = true;
        fixture.channel.frameHeaders.add(frame(2));
        fixture.reads.add(data(10));
        fixture.reads.add(data(11));

        assertNull(fixture.channel.receive());
        assertTrue(readData(fixture.channel).isOpen());

        assertSame(created, fixture.channel.receive());

        assertEquals(2, fixture.channel.parsedData.size());
        assertArrayEquals(new byte[] { 10 }, bytes(fixture.channel.parsedData.get(0)));
        assertArrayEquals(new byte[] { 10, 11 }, bytes(fixture.channel.parsedData.get(1)));
        assertArrayEquals(new byte[] { 10, 11 }, lastPooledBytes(fixture.channel.createdFrameData));
        assertTrue(created.frames.isEmpty());
    }

    @Test
    void receiveWakesReadsWhenEofArrivesWithBufferedData() throws Exception {
        fixture = fixtureWithInitialData(42);
        fixture.reads.add(eof());

        assertNull(fixture.channel.receive());

        assertEquals(1, fixture.channel.parsedData.size());
        assertArrayEquals(new byte[] { 42 }, bytes(fixture.channel.parsedData.get(0)));
        assertNull(readData(fixture.channel));
        verify(fixture.source).wakeupReads();
    }

    @Test
    void receiveMarksReadsBrokenAndPropagatesParseIOException() throws Exception {
        fixture = fixture();
        IOException failure = new IOException("bad frame");
        fixture.channel.parseFailure = failure;
        fixture.reads.add(data(1));

        IOException thrown = assertThrows(IOException.class, () -> fixture.channel.receive());

        assertSame(failure, thrown);
        assertSame(failure, fixture.channel.brokenSourceCause);
        assertEquals(1, fixture.channel.closeSubChannelsCount);
        assertNull(readData(fixture.channel));
        verify(fixture.source).close();
    }

    @Test
    void receiveReturnsNullAndClosesConnectionWhenBufferIsFreedDuringParse() throws Exception {
        fixture = fixture();
        fixture.channel.freeReadDataDuringParse = true;
        fixture.reads.add(data(1));

        assertNull(fixture.channel.receive());

        assertNull(fixture.channel.brokenSourceCause);
        verify(fixture.connection).close();
    }

    @Test
    void receiveRejectsDataAfterLastFrameAndBreaksReads() throws Exception {
        fixture = fixture();
        fixture.channel.lastFrameReceived = true;
        fixture.reads.add(data(1));

        assertNull(fixture.channel.receive());

        assertInstanceOf(ClosedChannelException.class, fixture.channel.brokenSourceCause);
        assertEquals(1, fixture.channel.closeSubChannelsCount);
        assertNull(readData(fixture.channel));
        verify(fixture.source).close();
    }

    @Test
    void receiveDeliversAllContinuationFragmentsToReceiver() throws Exception {
        fixture = fixture();
        RecordingSource receiver = new RecordingSource(fixture.channel);
        fixture.channel.channelsToCreate.add(receiver);
        fixture.channel.frameHeaders.add(frame(5));
        fixture.channel.lastFrameOnParse = true;
        fixture.reads.add(data(1, 2));
        fixture.reads.add(data(3, 4));
        fixture.reads.add(data(5));

        assertSame(receiver, fixture.channel.receive());
        assertNull(fixture.channel.receive());
        assertNull(fixture.channel.receive());

        assertEquals(2, receiver.frames.size());
        assertNull(fixture.channel.frameHeaders.peek());
        assertArrayEquals(new byte[] { 1, 2 }, lastPooledBytes(fixture.channel.createdFrameData));
        assertArrayEquals(new byte[] { 3, 4 }, bytes(receiver.frames.get(0).data));
        assertNull(receiver.frames.get(0).header);
        assertArrayEquals(new byte[] { 5 }, bytes(receiver.frames.get(1).data));
        assertNull(receiver.frames.get(1).header);
        assertNull(readData(fixture.channel));
    }

    @Test
    void receiveLeavesExtraBytesForNextFrameAfterShortFragments() throws Exception {
        fixture = fixture();
        RecordingSource first = new RecordingSource(fixture.channel);
        RecordingSource second = new RecordingSource(fixture.channel);
        fixture.channel.channelsToCreate.add(first);
        fixture.channel.channelsToCreate.add(second);
        fixture.channel.frameHeaders.add(frame(5));
        fixture.channel.frameHeaders.add(frame(1));
        fixture.reads.add(data(1, 2));
        fixture.reads.add(data(3, 4, 5, 6));
        // The retained buffer has one byte left, so the next read is a no-progress read.
        fixture.reads.add(noData());

        assertSame(first, fixture.channel.receive());
        assertNull(fixture.channel.receive());
        assertSame(second, fixture.channel.receive());

        assertEquals(1, first.frames.size());
        assertArrayEquals(new byte[] { 3, 4, 5 }, bytes(first.frames.get(0).data));
        assertTrue(second.frames.isEmpty());
        assertArrayEquals(new byte[] { 6 }, lastPooledBytes(fixture.channel.createdFrameData));
        assertEquals(3, fixture.readInvocations);
    }

    @Test
    void receiveRoutesIncompleteFrameToExistingChannelAndHandlesLastFrame() throws Exception {
        fixture = fixture();
        RecordingSource existing = new RecordingSource(fixture.channel);
        RecordingSource other = new RecordingSource(fixture.channel);
        fixture.channel.receivers.add(existing);
        fixture.channel.receivers.add(other);
        AbstractFramedChannelTestFrame header = frame(4, existing);
        fixture.channel.frameHeaders.add(header);
        fixture.channel.lastFrameOnParse = true;
        fixture.reads.add(data(1, 2));
        fixture.reads.add(data(3, 4));

        assertNull(fixture.channel.receive());

        assertEquals(1, existing.frames.size());
        assertSame(header, existing.frames.get(0).header);
        assertArrayEquals(new byte[] { 1, 2 }, bytes(existing.frames.get(0).data));
        assertEquals(1, other.brokenCount);
        assertEquals(0, existing.brokenCount);

        assertNull(fixture.channel.receive());

        assertEquals(2, existing.frames.size());
        assertNull(existing.frames.get(1).header);
        assertArrayEquals(new byte[] { 3, 4 }, bytes(existing.frames.get(1).data));
        assertNull(readData(fixture.channel));
        assertEquals(0, fixture.channel.createChannelCount);
    }

    @Test
    void receiveExistingChannelWithCompleteFrameDoesNotBecomeContinuationReceiver() throws Exception {
        fixture = fixture();
        RecordingSource existing = new RecordingSource(fixture.channel);
        RecordingSource next = new RecordingSource(fixture.channel);
        fixture.channel.channelsToCreate.add(next);
        AbstractFramedChannelTestFrame header = frame(2, existing);
        fixture.channel.frameHeaders.add(header);
        fixture.channel.frameHeaders.add(frame(1));
        fixture.reads.add(data(1, 2, 3));
        fixture.reads.add(noData());

        assertNull(fixture.channel.receive());
        assertSame(next, fixture.channel.receive());

        assertEquals(1, existing.frames.size());
        assertSame(header, existing.frames.get(0).header);
        assertArrayEquals(new byte[] { 1, 2 }, bytes(existing.frames.get(0).data));
        assertTrue(next.frames.isEmpty());
        assertArrayEquals(new byte[] { 3 }, lastPooledBytes(fixture.channel.createdFrameData));
    }

    @Test
    void receiveClosesFrameDataWhenCreateChannelRejectsFrame() throws Exception {
        fixture = fixture();
        fixture.channel.frameHeaders.add(frame(2));
        fixture.reads.add(data(1, 2));

        assertNull(fixture.channel.receive());

        assertEquals(1, fixture.channel.createChannelCount);
        assertEquals(1, fixture.channel.createdFrameData.size());
        assertFalse(fixture.channel.createdFrameData.get(0).isOpen());
    }

    @Test
    void receiveAllocatesNewBufferWhenStoredFreedBufferCannotBeUnfreed() throws Exception {
        fixture = fixtureWithInitialData(9);
        ReferenceCountedPooled oldReadData = readData(fixture.channel);
        oldReadData.close();
        fixture.channel.frameHeaders.add(frame(0));
        fixture.reads.add(data(5));

        assertNull(fixture.channel.receive());

        assertEquals(2, fixture.pool.allocated.size());
        assertNotSame(oldReadData, readData(fixture.channel));
        assertArrayEquals(new byte[] { 5 }, bytes(fixture.channel.parsedData.get(0)));
        assertFalse(fixture.pool.allocated.get(0).isOpen());
    }

    @Test
    void receiveRethrowsIllegalStateExceptionWhenBufferWasNotFreed() throws Exception {
        fixture = fixture();
        IllegalStateException failure = new IllegalStateException("protocol parser failure");
        fixture.channel.runtimeParseFailure = failure;
        fixture.reads.add(data(1));

        IllegalStateException thrown = assertThrows(IllegalStateException.class,
                () -> fixture.channel.receive());

        assertSame(failure, thrown);
        assertNull(fixture.channel.brokenSourceCause);
        verify(fixture.source, never()).close();
    }

    private Fixture fixture() throws Exception {
        return fixtureWithPool(new TrackingPool(new DefaultByteBufferPool(false, 8192)), null);
    }

    private Fixture fixtureWithInitialData(int... initialBytes) throws Exception {
        TrackingPool pool = new TrackingPool(new DefaultByteBufferPool(false, 8192));
        PooledByteBuffer initial = pool.allocate();
        ByteBuffer buffer = initial.getBuffer();
        for (int value : initialBytes) {
            buffer.put((byte) value);
        }
        buffer.flip();
        return fixtureWithPool(pool, initial);
    }

    private Fixture fixtureWithPool(TrackingPool pool, PooledByteBuffer initial) throws Exception {
        Fixture result = new Fixture(pool, initial);
        fixture = result;
        return result;
    }

    private static AbstractFramedChannelTestFrame frame(long length) {
        return frame(length, null);
    }

    private static AbstractFramedChannelTestFrame frame(long length,
            AbstractFramedStreamSourceChannel<?, ?, ?> existing) {
        return new AbstractFramedChannelTestFrame(length, existing);
    }

    private static ReadAction data(int... values) {
        return destination -> {
            for (int value : values) {
                assertTrue(destination.hasRemaining(), "test read script overflowed the destination buffer");
                destination.put((byte) value);
            }
            return values.length;
        };
    }

    private static ReadAction eof() {
        return destination -> -1;
    }

    private static ReadAction noData() {
        return destination -> 0;
    }

    private static byte[] lastBytes(List<ByteBuffer> buffers) {
        return bytes(buffers.get(buffers.size() - 1));
    }

    private static byte[] lastPooledBytes(List<PooledByteBuffer> buffers) {
        return bytes(buffers.get(buffers.size() - 1));
    }

    private static byte[] bytes(ByteBuffer buffer) {
        ByteBuffer copy = buffer.duplicate();
        byte[] result = new byte[copy.remaining()];
        copy.get(result);
        return result;
    }

    private static byte[] bytes(PooledByteBuffer buffer) {
        return bytes(buffer.getBuffer());
    }

    private static ReferenceCountedPooled readData(AbstractFramedChannel<?, ?, ?> channel) {
        return (ReferenceCountedPooled) getField(channel, "readData");
    }

    private static Object getField(Object target, String name) {
        try {
            Field field = AbstractFramedChannel.class.getDeclaredField(name);
            field.setAccessible(true);
            return field.get(target);
        } catch (ReflectiveOperationException e) {
            throw new AssertionError("Cannot read field " + name, e);
        }
    }

    private static void setField(Object target, String name, Object value) {
        try {
            Field field = AbstractFramedChannel.class.getDeclaredField(name);
            field.setAccessible(true);
            field.set(target, value);
        } catch (ReflectiveOperationException e) {
            throw new AssertionError("Cannot set field " + name, e);
        }
    }

    @FunctionalInterface
    private interface ReadAction {
        int read(ByteBuffer destination);
    }

    private static final class Fixture {
        final TrackingPool pool;
        final ConduitStreamSourceChannel source = mock(ConduitStreamSourceChannel.class);
        final ConduitStreamSinkChannel sink = mock(ConduitStreamSinkChannel.class);
        final StreamConnection connection = mock(StreamConnection.class);
        final Deque<ReadAction> reads = new ArrayDeque<>();
        final TestFramedChannel channel;
        int readInvocations;

        @SuppressWarnings({ "rawtypes", "unchecked" })
        Fixture(TrackingPool pool, PooledByteBuffer initial) throws Exception {
            this.pool = pool;
            ChannelListener.SimpleSetter<StreamSourceChannel> readSetter = new ChannelListener.SimpleSetter<>();
            ChannelListener.SimpleSetter<StreamSourceChannel> sourceCloseSetter = new ChannelListener.SimpleSetter<>();
            ChannelListener.SimpleSetter<StreamSinkChannel> writeSetter = new ChannelListener.SimpleSetter<>();
            ChannelListener.SimpleSetter<StreamSinkChannel> sinkCloseSetter = new ChannelListener.SimpleSetter<>();

            when(connection.getSourceChannel()).thenReturn(source);
            when(connection.getSinkChannel()).thenReturn(sink);
            when(source.getReadSetter()).thenReturn((ChannelListener.Setter) readSetter);
            when(source.getCloseSetter()).thenReturn((ChannelListener.Setter) sourceCloseSetter);
            when(sink.getWriteSetter()).thenReturn((ChannelListener.Setter) writeSetter);
            when(sink.getCloseSetter()).thenReturn((ChannelListener.Setter) sinkCloseSetter);
            when(source.read(any(ByteBuffer.class))).thenAnswer(invocation -> {
                readInvocations++;
                ReadAction action = reads.pollFirst();
                if (action == null) {
                    throw new AssertionError("receive() performed an unexpected read");
                }
                return action.read(invocation.getArgument(0));
            });

            channel = new TestFramedChannel(connection, pool, initial, OptionMap.EMPTY);
        }
        void close() throws Exception {
            try {
                channel.close();
            } finally {
                pool.close();
            }
        }
    }

    private static final class TrackingPool implements ByteBufferPool {
        final ByteBufferPool delegate;
        final List<PooledByteBuffer> allocated = new ArrayList<>();

        TrackingPool(ByteBufferPool delegate) {
            this.delegate = delegate;
        }

        @Override
        public PooledByteBuffer allocate() {
            PooledByteBuffer buffer = delegate.allocate();
            allocated.add(buffer);
            return buffer;
        }

        @Override
        public ByteBufferPool getArrayBackedPool() {
            return delegate.getArrayBackedPool();
        }

        @Override
        public void close() {
            delegate.close();
        }

        @Override
        public int getBufferSize() {
            return delegate.getBufferSize();
        }

        @Override
        public boolean isDirect() {
            return delegate.isDirect();
        }
    }

    private static final class TestFramedChannel
            extends AbstractFramedChannel<TestFramedChannel, RecordingSource, TestSink> {

        final Deque<AbstractFramedChannelTestFrame> frameHeaders = new ArrayDeque<>();
        final Deque<RecordingSource> channelsToCreate = new ArrayDeque<>();
        final List<ByteBuffer> parsedData = new ArrayList<>();
        final List<PooledByteBuffer> createdFrameData = new ArrayList<>();
        final Collection<AbstractFramedStreamSourceChannel<TestFramedChannel, RecordingSource, TestSink>> receivers =
                new ArrayList<>();

        IOException parseFailure;
        RuntimeException runtimeParseFailure;
        boolean freeReadDataDuringParse;
        boolean lastFrameOnParse;
        boolean returnNullOnNextParse;
        boolean lastFrameReceived;
        int lastDataReadCount;
        int createChannelCount;
        int closeSubChannelsCount;
        Throwable brokenSourceCause;

        TestFramedChannel(StreamConnection connection, ByteBufferPool pool, PooledByteBuffer initial,
                OptionMap settings) {
            super(connection, pool, new NoOpFramePriority(), initial, settings);
        }

        @Override
        protected IdleTimeoutConduit createIdleTimeoutChannel(StreamConnection connectedStreamChannel) {
            return null;
        }

        @Override
        protected RecordingSource createChannel(FrameHeaderData frameHeaderData, PooledByteBuffer frameData)
                throws IOException {
            createChannelCount++;
            createdFrameData.add(frameData);
            RecordingSource channel = channelsToCreate.pollFirst();
            if (channel == null) {
                return null;
            }
            return channel;
        }

        @Override
        protected FrameHeaderData parseFrame(ByteBuffer data) throws IOException {
            parsedData.add(ByteBuffer.wrap(bytes(data)));
            if (freeReadDataDuringParse) {
                readData(this).close();
                throw new IllegalStateException("read buffer was concurrently freed");
            }
            if (parseFailure != null) {
                throw parseFailure;
            }
            if (runtimeParseFailure != null) {
                throw runtimeParseFailure;
            }
            if (returnNullOnNextParse) {
                returnNullOnNextParse = false;
                return null;
            }
            AbstractFramedChannelTestFrame frame = frameHeaders.pollFirst();
            if (lastFrameOnParse && frame != null) {
                lastFrameReceived = true;
            }
            return frame;
        }

        @Override
        protected boolean isLastFrameReceived() {
            return lastFrameReceived;
        }

        @Override
        protected boolean isLastFrameSent() {
            return false;
        }

        @Override
        protected void lastDataRead() {
            lastDataReadCount++;
        }

        @Override
        protected void handleBrokenSourceChannel(Throwable e) {
            brokenSourceCause = e;
        }

        @Override
        protected void handleBrokenSinkChannel(Throwable e) {
        }

        @Override
        protected void closeSubChannels() {
            closeSubChannelsCount++;
        }

        @Override
        protected Collection<AbstractFramedStreamSourceChannel<TestFramedChannel, RecordingSource, TestSink>>
                getReceivers() {
            return receivers;
        }
    }

    private static final class RecordingSource
            extends AbstractFramedStreamSourceChannel<TestFramedChannel, RecordingSource, TestSink> {

        final List<ReceivedFrame> frames = new ArrayList<>();
        int brokenCount;

        RecordingSource(TestFramedChannel channel) {
            super(channel);
        }

        @Override
        protected void dataReady(FrameHeaderData headerData, PooledByteBuffer frameData) {
            frames.add(new ReceivedFrame(headerData, frameData));
        }

        @Override
        protected void markStreamBroken() {
            brokenCount++;
        }
    }

    private static final class ReceivedFrame {
        final FrameHeaderData header;
        final PooledByteBuffer data;

        ReceivedFrame(FrameHeaderData header, PooledByteBuffer data) {
            this.header = header;
            this.data = data;
        }
    }

    private static final class TestSink
            extends AbstractFramedStreamSinkChannel<TestFramedChannel, RecordingSource, TestSink> {

        TestSink(TestFramedChannel channel) {
            super(channel);
        }

        @Override
        protected boolean isLastFrame() {
            return false;
        }
    }

    private static final class AbstractFramedChannelTestFrame implements FrameHeaderData {
        final long frameLength;
        final AbstractFramedStreamSourceChannel<?, ?, ?> existingChannel;

        AbstractFramedChannelTestFrame(long frameLength,
                AbstractFramedStreamSourceChannel<?, ?, ?> existingChannel) {
            this.frameLength = frameLength;
            this.existingChannel = existingChannel;
        }

        @Override
        public long getFrameLength() {
            return frameLength;
        }

        @Override
        public AbstractFramedStreamSourceChannel<?, ?, ?> getExistingChannel() {
            return existingChannel;
        }
    }

    private static final class NoOpFramePriority
            implements FramePriority<TestFramedChannel, RecordingSource, TestSink> {

        @Override
        public boolean insertFrame(TestSink newFrame, List<TestSink> pendingFrames) {
            return false;
        }

        @Override
        public void frameAdded(TestSink addedFrame, List<TestSink> pendingFrames, Deque<TestSink> holdFrames) {
        }
    }
}
