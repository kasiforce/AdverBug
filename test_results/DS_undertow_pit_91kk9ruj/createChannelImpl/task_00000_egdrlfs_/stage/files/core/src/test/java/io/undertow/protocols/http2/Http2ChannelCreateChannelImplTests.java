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

package io.undertow.protocols.http2;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.DefaultByteBufferPool;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.xnio.ChannelExceptionHandler;
import org.xnio.ChannelPipe;
import org.xnio.IoUtils;
import org.xnio.OptionMap;
import org.xnio.Options;
import org.xnio.StreamConnection;
import org.xnio.Xnio;
import org.xnio.XnioWorker;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class Http2ChannelCreateChannelImplTests {

    private static XnioWorker worker;
    private static ByteBufferPool bufferPool;

    private RecordingHttp2Channel channel;
    private StreamConnection peerConnection;

    @BeforeAll
    static void startWorker() throws IOException {
        worker = Xnio.getInstance().createWorker(OptionMap.create(Options.WORKER_IO_THREADS, 1));
        bufferPool = new DefaultByteBufferPool(false, 1024);
    }

    @AfterAll
    static void stopWorker() throws InterruptedException {
        if (bufferPool != null) {
            bufferPool.close();
        }
        if (worker != null) {
            worker.shutdown();
            worker.awaitTermination(5, TimeUnit.SECONDS);
        }
    }

    @BeforeEach
    void createChannel() throws IOException {
        ChannelPipe<StreamConnection, StreamConnection> pipe = worker.getIoThread().createFullDuplexPipeConnection();
        channel = new RecordingHttp2Channel(pipe.getLeftSide(), false);
        peerConnection = pipe.getRightSide();
    }

    @AfterEach
    void closeChannel() {
        IoUtils.safeClose(channel);
        IoUtils.safeClose(peerConnection);
    }

    @Test
    void dataFrameIsRejectedWithProtocolErrorGoAway() throws IOException {
        TrackingPooledByteBuffer frameData = frameData(1, 2, 3);

        AbstractHttp2StreamSourceChannel result = invoke(
                parseFrame(Http2Channel.FRAME_TYPE_DATA, 0, 1, new byte[]{1, 2, 3}), frameData);

        assertNull(result);
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void serverRejectsPushPromiseWithGoAwayAndIOException() throws IOException {
        byte[] payload = intBytes(2);

        IOException exception = assertThrows(IOException.class,
                () -> invoke(parseFrame(Http2Channel.FRAME_TYPE_PUSH_PROMISE,
                        Http2Channel.HEADERS_FLAG_END_HEADERS, 1, payload), frameData()));

        assertTrue(exception.getMessage().contains("PUSH_PROMISE"));
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void clientAcceptsPushPromiseAndExposesPromisedMetadata() throws IOException {
        channel.setClientSideForTest(true);
        byte[] payload = intBytes(2);

        AbstractHttp2StreamSourceChannel result = invoke(
                parseFrame(Http2Channel.FRAME_TYPE_PUSH_PROMISE,
                        Http2Channel.HEADERS_FLAG_END_HEADERS, 1, payload), frameData());

        Http2PushPromiseStreamSourceChannel pushPromise = assertInstanceOf(
                Http2PushPromiseStreamSourceChannel.class, result);
        assertEquals(2, pushPromise.getPushedStreamId());
        assertEquals(1, pushPromise.getAssociatedStreamId());
        assertTrue(pushPromise.getHeaders().size() == 0);
        assertEquals(-1, pushPromise.read(ByteBuffer.allocate(1)));
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void newHeadersFrameCreatesSourceChannelAndRegistersIt() throws IOException {
        Http2StreamSourceChannel result = assertInstanceOf(Http2StreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                        Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), frameData()));

        assertEquals(1, result.getStreamId());
        assertTrue(result.getHeaders().size() == 0);
        assertSame(result, channel.getIncomingStream(1));
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void headersWithEndStreamAndEndHeadersCompletesTheSourceChannel() throws IOException {
        Http2StreamSourceChannel result = assertInstanceOf(Http2StreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                        Http2Channel.HEADERS_FLAG_END_HEADERS | Http2Channel.HEADERS_FLAG_END_STREAM,
                        1, new byte[0]), frameData()));

        assertEquals(-1, result.read(ByteBuffer.allocate(1)));
        assertNull(channel.getIncomingStream(1));
    }

    @Test
    void existingHeadersWithEndStreamAreAcceptedAsAReplacementChannel() throws IOException {
        invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), frameData());

        Http2StreamSourceChannel replacement = assertInstanceOf(Http2StreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                        Http2Channel.HEADERS_FLAG_END_HEADERS | Http2Channel.HEADERS_FLAG_END_STREAM,
                        1, new byte[0]), frameData()));

        assertEquals(1, replacement.getStreamId());
        assertEquals(-1, replacement.read(ByteBuffer.allocate(1)));
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void existingOpenHeadersWithoutEndStreamCauseProtocolGoAway() throws IOException {
        invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), frameData());
        TrackingPooledByteBuffer secondFrameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), secondFrameData);

        assertNull(result);
        assertTrue(secondFrameData.closed);
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void headersForAlreadyClosedSourceCauseProtocolGoAway() throws IOException {
        invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS | Http2Channel.HEADERS_FLAG_END_STREAM,
                1, new byte[0]), frameData());
        TrackingPooledByteBuffer secondFrameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), secondFrameData);

        assertNull(result);
        assertTrue(secondFrameData.closed);
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void headersWithWrongStreamParityCauseProtocolGoAway() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 2, new byte[0]), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void invalidHeadersResetTheStreamAndReturnNull() throws IOException {
        byte[] invalidHeaders = new byte[]{
                0x00, 0x07, ':','s','t','a','t','u','s', 0x03, '2','0','0'
        };

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS, 1, invalidHeaders), frameData());

        assertNull(result);
        assertEquals(List.of(new RstStream(1, Http2Channel.ERROR_PROTOCOL_ERROR)), channel.rstStreams);
    }

    @Test
    void headersDependingOnThemselvesResetTheStreamAndCloseFrameData() throws IOException {
        byte[] priorityData = new byte[]{0, 0, 0, 1, 16};
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                Http2Channel.HEADERS_FLAG_END_HEADERS | Http2Channel.HEADERS_FLAG_PRIORITY,
                1, priorityData), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertEquals(List.of(new RstStream(1, Http2Channel.ERROR_PROTOCOL_ERROR)), channel.rstStreams);
    }

    @Test
    void rstStreamWithZeroStreamIdThrowsConnectionErrorAndClosesFrameData() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        ConnectionErrorException exception = assertThrows(ConnectionErrorException.class,
                () -> invoke(parseFrame(Http2Channel.FRAME_TYPE_RST_STREAM, 0, 0, intBytes(8)), frameData));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, exception.getCode());
        assertTrue(frameData.closed);
    }

    @Test
    void rstStreamForAnExistingStreamReturnsChannelWithoutGoAway() throws IOException {
        Http2StreamSourceChannel source = assertInstanceOf(Http2StreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                        Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), frameData()));

        Http2RstStreamStreamSourceChannel result = assertInstanceOf(Http2RstStreamStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_RST_STREAM, 0, 1, intBytes(8)), frameData()));

        assertEquals(1, result.getStreamId());
        assertEquals(8, result.getErrorCode());
        assertThrows(IOException.class, () -> source.read(ByteBuffer.allocate(1)));
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void rstStreamForAnIdleStreamReturnsChannelAndGoAway() throws IOException {
        Http2RstStreamStreamSourceChannel result = assertInstanceOf(Http2RstStreamStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_RST_STREAM, 0, 3, intBytes(8)), frameData()));

        assertEquals(3, result.getStreamId());
        assertEquals(8, result.getErrorCode());
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void settingsFrameUpdatesStateAndReturnsSettingsChannel() throws IOException {
        byte[] payload = setting(Http2Setting.SETTINGS_MAX_FRAME_SIZE, 32768);

        Http2SettingsStreamSourceChannel result = assertInstanceOf(Http2SettingsStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_SETTINGS, 0, 0, payload), frameData()));

        assertEquals(32768, channel.getSendMaxFrameSize());
        assertEquals(1, result.getSettings().size());
        assertEquals(Http2Setting.SETTINGS_MAX_FRAME_SIZE, result.getSettings().get(0).getId());
        assertEquals(32768L, result.getSettings().get(0).getValue());
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void invalidSettingsSendGoAwayButStillReturnTheSettingsChannel() throws IOException {
        byte[] payload = setting(Http2Setting.SETTINGS_MAX_FRAME_SIZE, 1);

        Http2SettingsStreamSourceChannel result = assertInstanceOf(Http2SettingsStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_SETTINGS, 0, 0, payload), frameData()));

        assertEquals(1, result.getSettings().size());
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void settingsAcknowledgementWithoutPayloadReturnsSettingsChannel() throws IOException {
        Http2SettingsStreamSourceChannel result = assertInstanceOf(Http2SettingsStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_SETTINGS,
                        Http2Channel.SETTINGS_FLAG_ACK, 0, new byte[0]), frameData()));

        assertTrue(result.getSettings().isEmpty());
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void nonAckPingIsReturnedAndEchoedAsAcknowledgement() throws IOException {
        byte[] pingData = new byte[]{1, 2, 3, 4, 5, 6, 7, 8};
        TrackingPooledByteBuffer frameData = frameData();

        Http2PingStreamSourceChannel result = assertInstanceOf(Http2PingStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_PING, 0, 0, pingData), frameData));

        assertArrayEquals(pingData, result.getData());
        assertFalse(result.isAck());
        assertTrue(frameData.closed);
        assertEquals(1, channel.sentPings.size());
        assertArrayEquals(pingData, channel.sentPings.get(0).data);
        assertTrue(channel.sentPings.get(0).ack);
    }

    @Test
    void pingAcknowledgementIsReturnedWithoutEcho() throws IOException {
        byte[] pingData = new byte[]{8, 7, 6, 5, 4, 3, 2, 1};
        TrackingPooledByteBuffer frameData = frameData();

        Http2PingStreamSourceChannel result = assertInstanceOf(Http2PingStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_PING,
                        Http2Channel.PING_FLAG_ACK, 0, pingData), frameData));

        assertArrayEquals(pingData, result.getData());
        assertTrue(result.isAck());
        assertTrue(frameData.closed);
        assertTrue(channel.sentPings.isEmpty());
    }

    @Test
    void goAwayReturnsChannelMarksPeerGoneAwayAndResetsExistingStreams() throws IOException {
        Http2StreamSourceChannel source = assertInstanceOf(Http2StreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_HEADERS,
                        Http2Channel.HEADERS_FLAG_END_HEADERS, 1, new byte[0]), frameData()));
        byte[] payload = new byte[8];
        payload[3] = 1; // last good stream id
        TrackingPooledByteBuffer frameData = frameData();

        Http2GoAwayStreamSourceChannel result = assertInstanceOf(Http2GoAwayStreamSourceChannel.class,
                invoke(parseFrame(Http2Channel.FRAME_TYPE_GOAWAY, 0, 0, payload), frameData));

        assertEquals(0, result.getStatus());
        assertEquals(1, result.getLastGoodStreamId());
        assertTrue(channel.isPeerGoneAway());
        assertTrue(frameData.closed);
        assertThrows(IOException.class, () -> source.read(ByteBuffer.allocate(1)));
        assertEquals(List.of(Http2Channel.ERROR_NO_ERROR), channel.goAwayStatuses);
    }

    @Test
    void windowUpdateIsHandledInternallyAndReturnsNull() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_WINDOW_UPDATE,
                0, 0, intBytes(10)), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertTrue(channel.goAwayStatuses.isEmpty());
    }

    @Test
    void zeroConnectionWindowUpdateSendsProtocolGoAway() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_WINDOW_UPDATE,
                0, 0, intBytes(0)), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertEquals(List.of(Http2Channel.ERROR_PROTOCOL_ERROR), channel.goAwayStatuses);
    }

    @Test
    void nonSelfDependentPriorityFrameIsHandledInternallyAndClosed() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_PRIORITY,
                0, 5, new byte[]{0, 0, 0, 1, 16}), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertTrue(channel.rstStreams.isEmpty());
    }

    @Test
    void selfDependentPriorityFrameResetsItsStream() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(Http2Channel.FRAME_TYPE_PRIORITY,
                0, 5, new byte[]{0, 0, 0, 5, 16}), frameData);

        assertNull(result);
        assertEquals(List.of(new RstStream(5, Http2Channel.ERROR_PROTOCOL_ERROR)), channel.rstStreams);
        frameData.close();
    }

    @Test
    void unknownFrameTypeIsDroppedAndFrameDataIsClosed() throws IOException {
        TrackingPooledByteBuffer frameData = frameData();

        AbstractHttp2StreamSourceChannel result = invoke(parseFrame(0xfa, 0, 1, new byte[]{1, 2}), frameData);

        assertNull(result);
        assertTrue(frameData.closed);
        assertTrue(channel.goAwayStatuses.isEmpty());
        assertTrue(channel.rstStreams.isEmpty());
    }

    private AbstractHttp2StreamSourceChannel invoke(Http2FrameHeaderParser frame, PooledByteBuffer frameData)
            throws IOException {
        return channel.createChannelImpl(frame, frameData);
    }

    private Http2FrameHeaderParser parseFrame(int type, int flags, int streamId, byte[] payload) throws IOException {
        ByteBuffer frame = ByteBuffer.allocate(9 + payload.length);
        frame.put((byte) (payload.length >>> 16));
        frame.put((byte) (payload.length >>> 8));
        frame.put((byte) payload.length);
        frame.put((byte) type);
        frame.put((byte) flags);
        frame.putInt(streamId);
        frame.put(payload);
        frame.flip();

        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, null);
        assertTrue(parser.handle(frame), "frame should be fully parsed");
        return parser;
    }

    private static TrackingPooledByteBuffer frameData(int... values) {
        byte[] data = new byte[values.length];
        for (int i = 0; i < values.length; i++) {
            data[i] = (byte) values[i];
        }
        return new TrackingPooledByteBuffer(ByteBuffer.wrap(data));
    }

    private static byte[] intBytes(int value) {
        return new byte[]{
                (byte) (value >>> 24),
                (byte) (value >>> 16),
                (byte) (value >>> 8),
                (byte) value
        };
    }

    private static byte[] setting(int id, long value) {
        return new byte[]{
                (byte) (id >>> 8), (byte) id,
                (byte) (value >>> 24), (byte) (value >>> 16),
                (byte) (value >>> 8), (byte) value
        };
    }

    private static final class RecordingHttp2Channel extends Http2Channel {

        private final List<Integer> goAwayStatuses = new ArrayList<>();
        private final List<RstStream> rstStreams = new ArrayList<>();
        private final List<SentPing> sentPings = new ArrayList<>();
        private boolean clientSideForTest;

        private RecordingHttp2Channel(StreamConnection connection, boolean clientSide) {
            super(connection, "h2", bufferPool, null, clientSide, false, true, null, OptionMap.EMPTY);
        }

        @Override
        public boolean isClient() {
            return clientSideForTest;
        }

        void setClientSideForTest(boolean clientSideForTest) {
            this.clientSideForTest = clientSideForTest;
        }

        @Override
        public void sendGoAway(int status) {
            goAwayStatuses.add(status);
        }

        @Override
        public void sendRstStream(int streamId, int statusCode) {
            rstStreams.add(new RstStream(streamId, statusCode));
        }

        @Override
        void sendPing(byte[] data, ChannelExceptionHandler<AbstractHttp2StreamSinkChannel> exceptionHandler, boolean ack) {
            sentPings.add(new SentPing(Arrays.copyOf(data, data.length), ack));
        }
    }

    private static final class TrackingPooledByteBuffer implements PooledByteBuffer {

        private final ByteBuffer buffer;
        private boolean closed;

        private TrackingPooledByteBuffer(ByteBuffer buffer) {
            this.buffer = buffer;
        }

        @Override
        public ByteBuffer getBuffer() {
            return buffer;
        }

        @Override
        public void close() {
            closed = true;
        }

        @Override
        public boolean isOpen() {
            return !closed;
        }
    }

    private static final class RstStream {
        private final int streamId;
        private final int statusCode;

        private RstStream(int streamId, int statusCode) {
            this.streamId = streamId;
            this.statusCode = statusCode;
        }

        @Override
        public boolean equals(Object obj) {
            if (!(obj instanceof RstStream)) {
                return false;
            }
            RstStream other = (RstStream) obj;
            return streamId == other.streamId && statusCode == other.statusCode;
        }

        @Override
        public int hashCode() {
            return streamId * 31 + statusCode;
        }

        @Override
        public String toString() {
            return "RstStream{" + streamId + ", " + statusCode + '}';
        }
    }

    private static final class SentPing {
        private final byte[] data;
        private final boolean ack;

        private SentPing(byte[] data, boolean ack) {
            this.data = data;
            this.ack = ack;
        }
    }
}
