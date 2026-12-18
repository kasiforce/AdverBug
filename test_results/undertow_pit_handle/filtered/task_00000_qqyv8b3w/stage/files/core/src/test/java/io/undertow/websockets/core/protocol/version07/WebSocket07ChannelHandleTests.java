package io.undertow.websockets.core.protocol.version07;

import io.undertow.connector.ByteBufferPool;
import io.undertow.connector.PooledByteBuffer;
import io.undertow.server.DefaultByteBufferPool;
import io.undertow.websockets.core.StreamSinkFrameChannel;
import io.undertow.websockets.core.StreamSourceFrameChannel;
import io.undertow.websockets.core.WebSocketChannel;
import io.undertow.websockets.core.WebSocketFrameCorruptedException;
import io.undertow.websockets.extensions.ExtensionFunction;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.xnio.OptionMap;
import org.xnio.StreamConnection;
import org.xnio.XnioIoThread;
import org.xnio.conduits.EmptyStreamSourceConduit;
import org.xnio.conduits.NullStreamSinkConduit;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.easymock.EasyMock.createNiceMock;
import static org.easymock.EasyMock.replay;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Exercises {@link WebSocket07Channel.WebSocketFrameHeader#handle(ByteBuffer)} through
 * the production {@link WebSocket07Channel#receiveFrame()} entry point.
 */
class WebSocket07ChannelHandleTests {

    private DefaultByteBufferPool bufferPool;
    private final List<WebSocket07Channel> channels = new ArrayList<>();

    @BeforeEach
    void setUp() {
        bufferPool = new DefaultByteBufferPool(false, 1024);
    }

    @AfterEach
    void tearDown() throws IOException {
        for (WebSocket07Channel channel : channels) {
            channel.close();
        }
        bufferPool.close();
    }

    @Test
    void emptyBufferIsANoOpAndDoesNotCompleteTheFrame() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));
        ByteBuffer empty = ByteBuffer.allocate(0);

        header.handle(empty);

        assertFalse(header.isDone());
        assertFalse(empty.hasRemaining());

        // The same header must still be able to continue parsing from READING_FIRST.
        header.handle(bytes(0x81, 0x00));

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(0L, header.getFrameLength());
    }

    @Test
    void serverRejectsUnmaskedDataFrame() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(false, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x81, 0x00)));

        assertFalse(header.isDone());
    }

    @Test
    void clientAcceptsUnmaskedDataFrameAndLeavesPayloadUnconsumed() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));
        ByteBuffer data = bytes(0x81, 0x03, 'a', 'b', 'c');

        header.handle(data);

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(3L, header.getFrameLength());
        assertEquals(0, header.getMaskingKey());
        assertNull(header.getExistingChannel());
        assertEquals(3, data.remaining());
        assertEquals('a', data.get());
        assertEquals('b', data.get());
        assertEquals('c', data.get());
    }

    @Test
    void readsInlineMaskingKey() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(false, false));

        header.handle(bytes(0x82, 0x83, 0x01, 0x23, 0x45, 0x67));

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(3L, header.getFrameLength());
        assertEquals(0x01234567, header.getMaskingKey());
    }

    @Test
    void nonFinalDataFrameIncrementsFragmentationState() throws Exception {
        WebSocket07Channel channel = newChannel(true, false);
        WebSocket07Channel.WebSocketFrameHeader first = newHeader(channel);

        first.handle(bytes(0x01, 0x00));

        assertTrue(first.isDone());
        assertFalse(first.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader second = newHeader(channel);
        assertThrows(WebSocketFrameCorruptedException.class, () -> second.handle(bytes(0x81, 0x00)));
    }

    @Test
    void continuationOutsideFragmentedMessageIsRejected() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x80, 0x00)));

        assertFalse(header.isDone());
    }

    @Test
    void finalContinuationCompletesMessageAndResetsFragmentationState() throws Exception {
        WebSocket07Channel channel = newChannel(true, false);
        WebSocket07Channel.WebSocketFrameHeader first = newHeader(channel);

        first.handle(bytes(0x01, 0x00));
        assertFalse(first.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader continuation = newHeader(channel);
        continuation.handle(bytes(0x80, 0x00));
        assertTrue(continuation.isDone());
        assertTrue(continuation.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader nextMessage = newHeader(channel);
        nextMessage.handle(bytes(0x81, 0x00));
        assertTrue(nextMessage.isDone());
        assertTrue(nextMessage.isFinalFragment());
    }

    @ParameterizedTest
    @ValueSource(ints = {0x89, 0x8A})
    void finalPingAndPongDoNotResetFragmentedMessageState(int opcode) throws Exception {
        WebSocket07Channel channel = newChannel(true, false);
        WebSocket07Channel.WebSocketFrameHeader first = newHeader(channel);
        first.handle(bytes(0x01, 0x00));
        assertFalse(first.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader control = newHeader(channel);
        control.handle(bytes(opcode, 0x00));
        assertTrue(control.isDone());
        assertTrue(control.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader secondDataFrame = newHeader(channel);
        assertThrows(WebSocketFrameCorruptedException.class,
                () -> secondDataFrame.handle(bytes(0x81, 0x00)));
    }

    @Test
    void finalCloseFrameResetsFragmentedMessageState() throws Exception {
        WebSocket07Channel channel = newChannel(true, false);
        WebSocket07Channel.WebSocketFrameHeader first = newHeader(channel);
        first.handle(bytes(0x01, 0x00));

        WebSocket07Channel.WebSocketFrameHeader close = newHeader(channel);
        close.handle(bytes(0x88, 0x00));
        assertTrue(close.isDone());
        assertTrue(close.isFinalFragment());

        WebSocket07Channel.WebSocketFrameHeader nextMessage = newHeader(channel);
        nextMessage.handle(bytes(0x81, 0x00));
        assertTrue(nextMessage.isDone());
    }

    @ParameterizedTest
    @ValueSource(ints = {0x88, 0x89, 0x8A})
    void acceptsValidUnfragmentedControlFrames(int opcode) throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        header.handle(bytes(opcode, 0x00));

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(0L, header.getFrameLength());
    }

    @Test
    void acceptsControlFrameAtMaximumInlinePayloadLength() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        header.handle(bytes(0x89, 0x7D));

        assertTrue(header.isDone());
        assertEquals(125L, header.getFrameLength());
    }

    @Test
    void rejectsFragmentedControlFrame() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x09, 0x00)));

        assertFalse(header.isDone());
    }

    @ParameterizedTest
    @ValueSource(ints = {126, 127})
    void rejectsControlFrameWithExtendedPayloadLength(int payloadLengthMarker) {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class,
                () -> header.handle(bytes(0x89, payloadLengthMarker)));

        assertFalse(header.isDone());
    }

    @Test
    void rejectsReservedControlOpcode() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x8B, 0x00)));

        assertFalse(header.isDone());
    }

    @Test
    void rejectsCloseFrameWithSingleBytePayload() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x88, 0x01)));

        assertFalse(header.isDone());
    }

    @Test
    void rejectsReservedDataOpcode() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0x83, 0x00)));

        assertFalse(header.isDone());
    }

    @Test
    void rejectsReservedBitsWhenExtensionsAreNotSupported() {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        assertThrows(WebSocketFrameCorruptedException.class, () -> header.handle(bytes(0xC1, 0x00)));

        assertFalse(header.isDone());
    }

    @Test
    void acceptsReservedBitsWhenExtensionsAreSupported() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, true));

        header.handle(bytes(0xC1, 0x00));

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(0L, header.getFrameLength());
    }

    @Test
    void readsUnsignedSixteenBitPayloadLength() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        header.handle(bytes(0x82, 0x7E, 0xFF, 0xFF));

        assertTrue(header.isDone());
        assertEquals(65535L, header.getFrameLength());
    }

    @Test
    void readsMaskedSixteenBitPayloadLengthAndMaskingKey() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(false, false));

        header.handle(bytes(0x82, 0xFE, 0x01, 0x00, 0xDE, 0xAD, 0xBE, 0xEF));

        assertTrue(header.isDone());
        assertEquals(256L, header.getFrameLength());
        assertEquals(0xDEADBEEF, header.getMaskingKey());
    }

    @Test
    void readsSixtyFourBitPayloadLength() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(true, false));

        header.handle(bytes(0x82, 0x7F, 0x00, 0x00, 0x00, 0x00, 0x80, 0x00, 0x00, 0x00));

        assertTrue(header.isDone());
        assertEquals(1L << 31, header.getFrameLength());
    }

    @Test
    void parsesMaskedSixtyFourBitFrameAcrossOneByteBuffers() throws Exception {
        WebSocket07Channel.WebSocketFrameHeader header = newHeader(newChannel(false, false));
        int[] frame = {
                0x81, 0xFF,
                0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03,
                0x11, 0x22, 0x33, 0x44
        };

        for (int i = 0; i < frame.length; i++) {
            header.handle(bytes(frame[i]));
            if (i < frame.length - 1) {
                assertFalse(header.isDone(), "frame completed before all header bytes were supplied");
            }
        }

        assertTrue(header.isDone());
        assertTrue(header.isFinalFragment());
        assertEquals(3L, header.getFrameLength());
        assertEquals(0x11223344, header.getMaskingKey());
    }

    private WebSocket07Channel newChannel(boolean client, boolean extensionsSupported) {
        TestStreamConnection connection = new TestStreamConnection();
        Set<WebSocketChannel> openConnections = new HashSet<>();
        WebSocket07Channel channel = new WebSocket07Channel(
                connection,
                (ByteBufferPool) bufferPool,
                "ws://localhost/test",
                null,
                client,
                extensionsSupported,
                new NoopExtensionFunction(),
                openConnections,
                OptionMap.EMPTY);
        channels.add(channel);
        return channel;
    }

    private static WebSocket07Channel.WebSocketFrameHeader newHeader(WebSocket07Channel channel) {
        return (WebSocket07Channel.WebSocketFrameHeader) channel.receiveFrame();
    }

    private static ByteBuffer bytes(int... values) {
        byte[] data = new byte[values.length];
        for (int i = 0; i < values.length; i++) {
            data[i] = (byte) values[i];
        }
        return ByteBuffer.wrap(data);
    }

    private static final class TestStreamConnection extends StreamConnection {
        private TestStreamConnection() {
            super(newIoThread());
            XnioIoThread thread = newIoThread();
            setSourceConduit(new EmptyStreamSourceConduit(thread));
            setSinkConduit(new NullStreamSinkConduit(thread));
        }

        private static XnioIoThread newIoThread() {
            XnioIoThread thread = createNiceMock(XnioIoThread.class);
            replay(thread);
            return thread;
        }

        @Override
        public java.net.SocketAddress getPeerAddress() {
            return null;
        }

        @Override
        public java.net.SocketAddress getLocalAddress() {
            return null;
        }

        @Override
        protected void notifyReadClosed() {
        }

        @Override
        protected void notifyWriteClosed() {
        }
    }

    private static final class NoopExtensionFunction implements ExtensionFunction {
        @Override
        public boolean hasExtensionOpCode() {
            return false;
        }

        @Override
        public int writeRsv(int rsv) {
            return rsv;
        }

        @Override
        public PooledByteBuffer transformForWrite(PooledByteBuffer pooledBuffer,
                                                  StreamSinkFrameChannel channel,
                                                  boolean lastFrame) {
            return pooledBuffer;
        }

        @Override
        public PooledByteBuffer transformForRead(PooledByteBuffer pooledBuffer,
                                                 StreamSourceFrameChannel channel,
                                                 boolean lastFragmentOfMessage) {
            return pooledBuffer;
        }

        @Override
        public void dispose() {
        }
    }
}
