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

package io.undertow.server.handlers.builder;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;

import org.junit.jupiter.api.Test;

class PredicatedHandlersParserTokenizeTests {

    @Test
    void emptyAndWhitespaceOnlyInputsProduceNoTokens() {
        assertTokens("", List.of());
        assertTokens(" \t  \t", List.of());
    }

    @Test
    void splitsWordsOnWhitespaceAndRecordsDelimiterPositions() {
        assertTokens("hello world\tgoodbye", List.of(
                token("hello", 5),
                token("world", 11),
                token("goodbye", 19)));
    }

    @Test
    void emitsStructuralCharactersAsIndividualTokens() {
        assertTokens("a=(b,[c]);", List.of(
                token("a", 1),
                token("=", 1),
                token("(", 2),
                token("b", 4),
                token(",", 4),
                token("[", 5),
                token("c", 7),
                token("]", 7),
                token(")", 8),
                token(";", 9)));
    }

    @Test
    void emitsOpeningAndClosingBracesAndSplitsAdjacentContent() {
        assertTokens("{x;y}", List.of(
                token("{", 0),
                token("x", 2),
                token(";", 2),
                token("y", 4),
                token("}", 4)));
    }

    @Test
    void recognizesArrowAsOneToken() {
        assertTokens("a -> b", List.of(
                token("a", 1),
                token(PredicatedHandlersParser.ARROW, 3),
                token("b", 6)));

        assertTokens("a->b", List.of(
                token("a", 2),
                token(PredicatedHandlersParser.ARROW, 2),
                token("b", 4)));
    }

    @Test
    void stripsQuotesAndPreservesWhitespaceInsideStrings() {
        assertTokens("\"hello world\" 'next'", List.of(
                token("hello world", 12),
                token("next", 19)));
    }

    @Test
    void supportsEscapedStringDelimiters() {
        assertTokens("\"say \\\"hi\\\"\"", List.of(token("say \"hi\"", 11)));
        assertTokens("'it\\'s'", List.of(token("it's", 6)));
    }

    @Test
    void emptyQuotedStringProducesAnEmptyToken() {
        assertTokens("\"\"", List.of(token("", 1)));
    }

    @Test
    void newlineInsideQuotedStringEmitsTheStringAndALineBreak() {
        assertTokens("\"abc\n", List.of(
                token("abc", 4),
                token("\n", 4)));
        assertTokens("\"abc\r", List.of(
                token("abc", 4),
                token("\n", 4)));
    }

    @Test
    void rejectsAClosingQuoteAfterANewlineTerminatedAString() {
        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class,
                () -> PredicatedHandlersParser.tokenize("\"abc\ndef\""));

        assertTrue(exception.getMessage().contains("Unexpected token"), exception.getMessage());
    }

    @Test
    void leavesUnterminatedQuotedStringAsTheFinalToken() {
        assertTokens("\"unfinished", List.of(token("unfinished", 11)));
    }

    @Test
    void rejectsAQuoteImmediatelyFollowingUnquotedContent() {
        IllegalArgumentException exception = assertThrows(IllegalArgumentException.class,
                () -> PredicatedHandlersParser.tokenize("foo\"bar\""));

        assertTrue(exception.getMessage().contains("Unexpected token"), exception.getMessage());
    }

    @Test
    void ignoresHashCommentsOnlyAtTheStartOfALine() {
        assertTokens("# ignored\nfoo\n# ignored too\nbar\n", List.of(
                token("foo", 13),
                token("\n", 13),
                token("bar", 31),
                token("\n", 31)));

        assertTokens("first foo#bar #baz", List.of(
                token("first", 5),
                token("foo#bar", 13),
                token("#baz", 18)));
    }

    @Test
    void aCommentOnlyInputProducesNoTokens() {
        assertTokens("# entire line is a comment", List.of());
    }

    @Test
    void preservesVariableSyntaxAsOneUnsplitToken() {
        assertTokens("${foo.bar},baz", List.of(
                token("${foo.bar}", 10),
                token(",", 10),
                token("baz", 14)));

        assertTokens("%{foo-bar}", List.of(token("%{foo-bar}", 10)));
    }

    @Test
    void percentageAndDollarAreOrdinaryCharactersOutsideVariables() {
        assertTokens("100% off $5", List.of(
                token("100%", 4),
                token("off", 8),
                token("$5", 11)));
    }

    @Test
    void ignoresNewlinesWhileInsideParentheses() {
        assertTokens("foo(bar\nbaz)\nqux", List.of(
                token("foo", 3),
                token("(", 3),
                token("barbaz", 11),
                token(")", 11),
                token("\n", 12),
                token("qux", 16)));
    }

    @Test
    void recognizesCarriageReturnsAsLineBreaksAndSkipsRepeatedWhitespace() {
        assertTokens("one \r\n two\rthree", List.of(
                token("one", 3),
                token("\n", 4),
                token("\n", 5),
                token("two", 10),
                token("\n", 10),
                token("three", 16)));
    }

    @Test
    void recordsEndOfInputPositionForFinalToken() {
        assertTokens("  final-token  ", List.of(token("final-token", 13)));
    }

    private static void assertTokens(String input, List<TokenView> expected) {
        List<TokenView> actual = PredicatedHandlersParser.tokenize(input).stream()
                .map(value -> new TokenView(value.getToken(), value.getPosition()))
                .toList();
        assertEquals(expected, actual);
    }

    private static TokenView token(String text, int position) {
        return new TokenView(text, position);
    }

    private record TokenView(String text, int position) {
    }
}
