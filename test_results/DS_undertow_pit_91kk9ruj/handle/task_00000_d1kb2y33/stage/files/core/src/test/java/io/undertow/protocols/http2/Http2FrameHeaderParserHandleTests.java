package io.undertow.protocols.http2;

import static org.easymock.EasyMock.createMock;
import static org.easymock.EasyMock.expect;
import static org.easymock.EasyMock.replay;
import static org.easymock.EasyMock.verify;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.List;

import io.undertow.UndertowMessages;
import org.junit.jupiter.api.Test;

/**
 * Unit tests for {@link Http2FrameHeaderParser#handle(ByteBuffer)}.
 *
 * <p>The tests drive the frame header parser directly with HTTP/2 wire bytes and
 * assert its observable contract: return values, parsing progress, selected frame
 * parser, state transitions (in particular continuation handling), protocol
 * exceptions and channel interactions such as sending GOAWAY frames.</p>
 */
class Http2FrameHeaderParserHandleTests {

    private static final int FRAME_TYPE_DATA = Http2Channel.FRAME_TYPE_DATA;
    private static final int FRAME_TYPE_HEADERS = Http2Channel.FRAME_TYPE_HEADERS;
    private static final int FRAME_TYPE_PRIORITY = Http2Channel.FRAME_TYPE_PRIORITY;
    private static final int FRAME_TYPE_RST_STREAM = Http2Channel.FRAME_TYPE_RST_STREAM;
    private static final int FRAME_TYPE_SETTINGS = Http2Channel.FRAME_TYPE_SETTINGS;
    private static final int FRAME_TYPE_PUSH_PROMISE = Http2Channel.FRAME_TYPE_PUSH_PROMISE;
    private static final int FRAME_TYPE_PING = Http2Channel.FRAME_TYPE_PING;
    private static final int FRAME_TYPE_GOAWAY = Http2Channel.FRAME_TYPE_GOAWAY;
    private static final int FRAME_TYPE_WINDOW_UPDATE = Http2Channel.FRAME_TYPE_WINDOW_UPDATE;
    private static final int FRAME_TYPE_CONTINUATION = Http2Channel.FRAME_TYPE_CONTINUATION;

    // ---------------------------------------------------------------------
    // Header parsing
    // ---------------------------------------------------------------------

    @Test
    void returnsFalseAndRetainsProgressWhenHeaderIsIncomplete() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        byte[] header = headerBytes(0, 0xFA, 0x00, 0);

        ByteBuffer firstPart = ByteBuffer.wrap(Arrays.copyOfRange(header, 0, 5));
        assertFalse(parser.handle(firstPart), "an incomplete 9-byte header must not start an HTTP/2 frame");
        assertNull(parser.getParser(), "no frame parser may be selected before the header is complete");
        assertEquals(5, firstPart.position(), "all supplied header bytes should be consumed");
        assertEquals(5, parser.read, "the parser should remember the number of header bytes read");

        ByteBuffer secondPart = ByteBuffer.wrap(Arrays.copyOfRange(header, 5, 9));
        assertTrue(parser.handle(secondPart), "the frame should complete once the remaining header bytes arrive");
        assertInstanceOf(Http2DiscardParser.class, parser.getParser());
        assertEquals(0xFA, parser.type);
        assertEquals(0, parser.length);
        assertEquals(0, parser.streamId);
    }

    @Test
    void returnsFalseForEmptyBuffer() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        assertFalse(parser.handle(ByteBuffer.allocate(0)));
        assertNull(parser.getParser());
        assertEquals(0, parser.read);
    }

    @Test
    void parsesHeaderFieldsAndMasksTheReservedStreamIdBit() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        // Unknown frame type with zero length, all flag bits set and the reserved
        // (most significant) stream-id bit set.
        ByteBuffer frame = frame(0, 0xFC, 0xAB, 0x8000002A);

        assertTrue(parser.handle(frame));

        assertEquals(0, parser.length);
        assertEquals(0xFC, parser.type);
        assertEquals(0xAB, parser.flags);
        assertEquals(0x2A, parser.streamId, "the reserved stream-id bit must be masked out");
    }

    @Test
    void parsesFullThreeByteFrameLength() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frame(0x010203, FRAME_TYPE_DATA, 0, 1);

        // DATA without padding is considered finished as soon as its header has
        // been parsed; its body is left for the stream channel.
        assertTrue(parser.handle(frame));

        assertEquals(0x010203, parser.length);
        assertEquals(0x010203, parser.getActualLength());
        assertEquals(9, frame.position());
    }

    // ---------------------------------------------------------------------
    // Continuation expectation guard
    // ---------------------------------------------------------------------

    @Test
    void rejectsNonContinuationFrameWhileAContinuationIsPending() throws IOException {
        Http2HeadersParser pending = new Http2HeadersParser(0, new HpackDecoder(), false, -1, 3, -1);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, pending);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_DATA, 0, 3)));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.expectedContinuationFrame(), error.getMessage());
    }

    // ---------------------------------------------------------------------
    // DATA
    // ---------------------------------------------------------------------

    @Test
    void dataFrameWithZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_DATA, 0, 0)));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustNotBeZeroForFrameType(FRAME_TYPE_DATA),
                error.getMessage());
    }

    @Test
    void dataFrameWithoutPaddingFinishesAfterItsHeaderAndLeavesBodyUnread() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(5, FRAME_TYPE_DATA, 0, 1,
                new byte[]{'h', 'e', 'l', 'l', 'o'});

        assertTrue(parser.handle(frame));

        assertInstanceOf(Http2DataFrameParser.class, parser.getParser());
        assertTrue(parser.getParser().isFinished());
        assertEquals(9, frame.position(), "the DATA payload must remain available to the stream");
    }

    @Test
    void paddedDataFrameWithZeroLengthIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_DATA, Http2Channel.DATA_FLAG_PADDED, 1)));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
    }

    @Test
    void paddedDataFrameConsumesPaddingLengthAndFinishes() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(3, FRAME_TYPE_DATA, Http2Channel.DATA_FLAG_PADDED, 1,
                new byte[]{2, 0, 0});

        assertTrue(parser.handle(frame));

        assertInstanceOf(Http2DataFrameParser.class, parser.getParser());
        assertTrue(parser.getParser().isFinished());
        assertEquals(2, parser.length, "the padding-length octet is deducted from the frame length");
        assertEquals(10, frame.position(), "only the padding-length octet is consumed by the header parser");
    }

    @Test
    void paddedDataFrameWithPaddingLargerThanPayloadIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(2, FRAME_TYPE_DATA, Http2Channel.DATA_FLAG_PADDED, 1,
                new byte[]{5, 0});

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
    }

    @Test
    void paddedDataFrameCanBeCompletedAcrossCalls() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer headerOnly = frame(1, FRAME_TYPE_DATA, Http2Channel.DATA_FLAG_PADDED, 1);

        assertFalse(parser.handle(headerOnly), "the padding-length octet has not arrived yet");
        assertNotNull(parser.getParser());
        assertFalse(parser.getParser().isFinished());

        ByteBuffer paddingOctet = ByteBuffer.wrap(new byte[]{0});
        assertTrue(parser.handle(paddingOctet), "the frame completes when the padding octet arrives");
        assertTrue(parser.getParser().isFinished());
    }

    // ---------------------------------------------------------------------
    // HEADERS
    // ---------------------------------------------------------------------

    @Test
    void headersFrameWithZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_HEADERS, Http2Channel.HEADERS_FLAG_END_HEADERS, 0)));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustNotBeZeroForFrameType(FRAME_TYPE_HEADERS),
                error.getMessage());
    }

    @Test
    void headersFrameWithoutEndHeadersRemainsThePendingContinuationParser() throws IOException {
        Http2Channel channel = channelReturning(new HpackDecoder());
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, null);

        assertTrue(parser.handle(frame(0, FRAME_TYPE_HEADERS, 0, 5)));

        Http2HeadersParser headersParser = assertInstanceOf(Http2HeadersParser.class, parser.getParser());
        assertSame(headersParser, parser.getContinuationParser(),
                "without END_HEADERS the header block parser must be remembered for continuation frames");
        verify(channel);
    }

    @Test
    void headersFrameWithEndHeadersDoesNotLeaveAPendingContinuationParser() throws IOException {
        Http2Channel channel = channelReturning(new HpackDecoder());
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, null);

        assertTrue(parser.handle(frame(0, FRAME_TYPE_HEADERS, Http2Channel.HEADERS_FLAG_END_HEADERS, 5)));

        assertInstanceOf(Http2HeadersParser.class, parser.getParser());
        assertNull(parser.getContinuationParser());
        verify(channel);
    }

    // ---------------------------------------------------------------------
    // PUSH_PROMISE
    // ---------------------------------------------------------------------

    @Test
    void pushPromiseFrameWithEndHeadersSelectsAPushPromiseParser() throws IOException {
        Http2Channel channel = channelReturning(new HpackDecoder());
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, null);

        assertTrue(parser.handle(frame(0, FRAME_TYPE_PUSH_PROMISE, Http2Channel.HEADERS_FLAG_END_HEADERS, 1)));

        assertInstanceOf(Http2PushPromiseParser.class, parser.getParser());
        assertNull(parser.getContinuationParser());
        verify(channel);
    }

    // ---------------------------------------------------------------------
    // CONTINUATION
    // ---------------------------------------------------------------------

    @Test
    void continuationWithoutPendingHeaderBlockSendsGoAwayAndThrows() throws IOException {
        Http2Channel channel = createMock(Http2Channel.class);
        channel.sendGoAway(Http2Channel.ERROR_PROTOCOL_ERROR);
        replay(channel);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, null);

        IOException error = assertThrows(IOException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_CONTINUATION, Http2Channel.HEADERS_FLAG_END_HEADERS, 5)));

        assertEquals(UndertowMessages.MESSAGES.http2ContinuationFrameNotExpected().getMessage(), error.getMessage());
        verify(channel);
    }

    @Test
    void continuationForADifferentStreamSendsGoAwayAndThrows() throws IOException {
        Http2HeadersParser pending = new Http2HeadersParser(0, new HpackDecoder(), false, -1, 3, -1);
        Http2Channel channel = createMock(Http2Channel.class);
        channel.sendGoAway(Http2Channel.ERROR_PROTOCOL_ERROR);
        replay(channel);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, pending);

        IOException error = assertThrows(IOException.class,
                () -> parser.handle(frame(0, FRAME_TYPE_CONTINUATION, Http2Channel.HEADERS_FLAG_END_HEADERS, 5)));

        assertEquals(UndertowMessages.MESSAGES.http2ContinuationFrameNotExpected().getMessage(), error.getMessage());
        verify(channel);
    }

    @Test
    void continuationForTheSameStreamReusesThePendingParserAndClearsItOnEndHeaders() throws IOException {
        Http2HeadersParser pending = new Http2HeadersParser(0, new HpackDecoder(), false, -1, 5, -1);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, pending);

        assertTrue(parser.handle(frame(0, FRAME_TYPE_CONTINUATION, Http2Channel.HEADERS_FLAG_END_HEADERS, 5)));

        assertSame(pending, parser.getParser(), "the pending header block parser must be reused");
        assertNull(parser.getContinuationParser(), "END_HEADERS completes the header block");
    }

    @Test
    void continuationWithoutEndHeadersKeepsThePendingParser() throws IOException {
        Http2HeadersParser pending = new Http2HeadersParser(0, new HpackDecoder(), false, -1, 5, -1);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, pending);

        assertTrue(parser.handle(frame(0, FRAME_TYPE_CONTINUATION, 0, 5)));

        assertSame(pending, parser.getParser());
        assertSame(pending, parser.getContinuationParser());
    }

    @Test
    void continuationThatExceedsMaxHeaderListSizeSendsGoAwayAndDoesNotFinish() throws IOException {
        Http2HeadersParser pending = new Http2HeadersParser(0, new HpackDecoder(), false, -1, 5, 1);
        Http2Channel channel = createMock(Http2Channel.class);
        channel.sendGoAway(Http2Channel.ERROR_PROTOCOL_ERROR);
        replay(channel);
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(channel, pending);

        assertFalse(parser.handle(frame(2, FRAME_TYPE_CONTINUATION, Http2Channel.HEADERS_FLAG_END_HEADERS, 5)),
                "the continuation payload has not been received");
        assertNull(parser.getContinuationParser());
        verify(channel);
    }

    // ---------------------------------------------------------------------
    // RST_STREAM
    // ---------------------------------------------------------------------

    @Test
    void rstStreamWithWrongLengthIsAFrameSizeError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(3, FRAME_TYPE_RST_STREAM, 0, 1)));

        assertEquals(Http2Channel.ERROR_FRAME_SIZE_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.incorrectFrameSize(), error.getMessage());
    }

    @Test
    void rstStreamWithValidLengthParsesTheErrorCode() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(4, FRAME_TYPE_RST_STREAM, 0, 1, intBytes(Http2Channel.ERROR_CANCEL));

        assertTrue(parser.handle(frame));

        Http2RstStreamParser rst = assertInstanceOf(Http2RstStreamParser.class, parser.getParser());
        assertEquals(Http2Channel.ERROR_CANCEL, rst.getErrorCode());
        assertEquals(13, frame.position());
    }

    // ---------------------------------------------------------------------
    // GOAWAY
    // ---------------------------------------------------------------------

    @Test
    void goAwayWithNonZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(8, FRAME_TYPE_GOAWAY, 0, 1, new byte[8])));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustBeZeroForFrameType(FRAME_TYPE_GOAWAY),
                error.getMessage());
    }

    @Test
    void goAwayWithZeroStreamIdParsesLastGoodStreamAndStatusCode() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        byte[] payload = new byte[]{0, 0, 0, 3, 0, 0, 0, Http2Channel.ERROR_NO_ERROR};
        ByteBuffer frame = frameWithPayload(8, FRAME_TYPE_GOAWAY, 0, 0, payload);

        assertTrue(parser.handle(frame));

        Http2GoAwayParser goAway = assertInstanceOf(Http2GoAwayParser.class, parser.getParser());
        assertEquals(3, goAway.getLastGoodStreamId());
        assertEquals(Http2Channel.ERROR_NO_ERROR, goAway.getStatusCode());
    }

    // ---------------------------------------------------------------------
    // PING
    // ---------------------------------------------------------------------

    @Test
    void pingWithWrongLengthIsAFrameSizeError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(7, FRAME_TYPE_PING, 0, 0, new byte[7])));

        assertEquals(Http2Channel.ERROR_FRAME_SIZE_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.invalidPingSize(), error.getMessage());
    }

    @Test
    void pingWithNonZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(8, FRAME_TYPE_PING, 0, 1, new byte[8])));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustBeZeroForFrameType(FRAME_TYPE_PING),
                error.getMessage());
    }

    @Test
    void validPingParsesItsEightPayloadBytes() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        byte[] payload = new byte[]{1, 2, 3, 4, 5, 6, 7, 8};
        ByteBuffer frame = frameWithPayload(8, FRAME_TYPE_PING, 0, 0, payload);

        assertTrue(parser.handle(frame));

        Http2PingParser ping = assertInstanceOf(Http2PingParser.class, parser.getParser());
        assertArrayEquals(payload, ping.getData());
        assertEquals(17, frame.position());
    }

    // ---------------------------------------------------------------------
    // SETTINGS
    // ---------------------------------------------------------------------

    @Test
    void settingsWithLengthNotMultipleOfSixIsAFrameSizeError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(5, FRAME_TYPE_SETTINGS, 0, 0, new byte[5])));

        assertEquals(Http2Channel.ERROR_FRAME_SIZE_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.incorrectFrameSize(), error.getMessage());
    }

    @Test
    void settingsWithNonZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(6, FRAME_TYPE_SETTINGS, 0, 1, new byte[6])));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustBeZeroForFrameType(FRAME_TYPE_SETTINGS),
                error.getMessage());
    }

    @Test
    void validSettingsFrameParsesItsSettings() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        // setting id 3 (MAX_CONCURRENT_STREAMS), value 100
        byte[] payload = new byte[]{0, 3, 0, 0, 0, 100};
        ByteBuffer frame = frameWithPayload(6, FRAME_TYPE_SETTINGS, 0, 0, payload);

        assertTrue(parser.handle(frame));

        Http2SettingsParser settings = assertInstanceOf(Http2SettingsParser.class, parser.getParser());
        List<Http2Setting> parsed = settings.getSettings();
        assertEquals(1, parsed.size());
        assertEquals(3, parsed.get(0).getId());
        assertEquals(100L, parsed.get(0).getValue());
    }

    // ---------------------------------------------------------------------
    // WINDOW_UPDATE
    // ---------------------------------------------------------------------

    @Test
    void windowUpdateWithWrongLengthIsAFrameSizeError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(3, FRAME_TYPE_WINDOW_UPDATE, 0, 1, new byte[3])));

        assertEquals(Http2Channel.ERROR_FRAME_SIZE_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.incorrectFrameSize(), error.getMessage());
    }

    @Test
    void validWindowUpdateParsesTheDelta() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(4, FRAME_TYPE_WINDOW_UPDATE, 0, 1, intBytes(1234));

        assertTrue(parser.handle(frame));

        Http2WindowUpdateParser windowUpdate = assertInstanceOf(Http2WindowUpdateParser.class, parser.getParser());
        assertEquals(1234, windowUpdate.getDeltaWindowSize());
    }

    // ---------------------------------------------------------------------
    // PRIORITY
    // ---------------------------------------------------------------------

    @Test
    void priorityWithWrongLengthIsAFrameSizeError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(4, FRAME_TYPE_PRIORITY, 0, 1, new byte[4])));

        assertEquals(Http2Channel.ERROR_FRAME_SIZE_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.incorrectFrameSize(), error.getMessage());
    }

    @Test
    void priorityWithZeroStreamIdIsAProtocolError() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);

        ConnectionErrorException error = assertThrows(ConnectionErrorException.class,
                () -> parser.handle(frame(5, FRAME_TYPE_PRIORITY, 0, 0, new byte[5])));

        assertEquals(Http2Channel.ERROR_PROTOCOL_ERROR, error.getCode());
        assertEquals(UndertowMessages.MESSAGES.streamIdMustNotBeZeroForFrameType(FRAME_TYPE_PRIORITY),
                error.getMessage());
    }

    @Test
    void validPriorityParsesDependencyExclusiveFlagAndWeight() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        // dependency stream 4 with the exclusive bit set, weight 16
        byte[] payload = new byte[]{(byte) 0x80, 0, 0, 4, 16};
        ByteBuffer frame = frameWithPayload(5, FRAME_TYPE_PRIORITY, 0, 3, payload);

        assertTrue(parser.handle(frame));

        Http2PriorityParser priority = assertInstanceOf(Http2PriorityParser.class, parser.getParser());
        assertEquals(4, priority.getStreamDependency());
        assertTrue(priority.isExclusive());
        assertEquals(16, priority.getWeight());
    }

    // ---------------------------------------------------------------------
    // Unknown frame types
    // ---------------------------------------------------------------------

    @Test
    void unknownFrameTypeIsDiscardedCompletely() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer frame = frameWithPayload(3, 0xFA, 0, 1, new byte[]{7, 8, 9});

        assertTrue(parser.handle(frame));

        assertInstanceOf(Http2DiscardParser.class, parser.getParser());
        assertEquals(12, frame.position());
        assertTrue(parser.getParser().isFinished());
    }

    @Test
    void unknownFrameTypeWaitsForItsWholePayload() throws IOException {
        Http2FrameHeaderParser parser = new Http2FrameHeaderParser(null, null);
        ByteBuffer headerOnly = frame(3, 0xFA, 0, 1);

        assertFalse(parser.handle(headerOnly));
        assertInstanceOf(Http2DiscardParser.class, parser.getParser());
        assertFalse(parser.getParser().isFinished());

        assertTrue(parser.handle(ByteBuffer.wrap(new byte[]{7, 8, 9})));
        assertTrue(parser.getParser().isFinished());
    }

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------

    private static Http2Channel channelReturning(HpackDecoder decoder) {
        Http2Channel channel = createMock(Http2Channel.class);
        expect(channel.getDecoder()).andReturn(decoder);
        expect(channel.isClient()).andReturn(false);
        expect(channel.getMaxHeaders()).andReturn(-1);
        expect(channel.getMaxHeaderListSize()).andReturn(-1);
        replay(channel);
        return channel;
    }

    private static ByteBuffer frame(int length, int type, int flags, int rawStreamId) {
        return ByteBuffer.wrap(headerBytes(length, type, flags, rawStreamId));
    }

    private static ByteBuffer frame(int length, int type, int flags, int rawStreamId, byte[] payload) {
        return frameWithPayload(length, type, flags, rawStreamId, payload);
    }

    private static ByteBuffer frameWithPayload(int length, int type, int flags, int rawStreamId, byte[] payload) {
        byte[] header = headerBytes(length, type, flags, rawStreamId);
        ByteBuffer buffer = ByteBuffer.allocate(header.length + payload.length);
        buffer.put(header);
        buffer.put(payload);
        buffer.flip();
        return buffer;
    }

    private static byte[] headerBytes(int length, int type, int flags, int rawStreamId) {
        ByteBuffer buffer = ByteBuffer.allocate(9);
        buffer.put((byte) (length >>> 16));
        buffer.put((byte) (length >>> 8));
        buffer.put((byte) length);
        buffer.put((byte) type);
        buffer.put((byte) flags);
        buffer.put((byte) (rawStreamId >>> 24));
        buffer.put((byte) (rawStreamId >>> 16));
        buffer.put((byte) (rawStreamId >>> 8));
        buffer.put((byte) rawStreamId);
        return buffer.array();
    }

    private static byte[] intBytes(int value) {
        return new byte[]{
                (byte) (value >>> 24),
                (byte) (value >>> 16),
                (byte) (value >>> 8),
                (byte) value
        };
    }
}
