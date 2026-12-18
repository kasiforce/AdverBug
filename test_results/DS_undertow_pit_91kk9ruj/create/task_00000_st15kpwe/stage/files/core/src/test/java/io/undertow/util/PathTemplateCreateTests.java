/*
 * JBoss, Home of Professional Open Source.
 * Copyright 2014 Red Hat, Inc., and individual contributors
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

package io.undertow.util;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.HashMap;
import java.util.Map;
import java.util.Set;

import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

/**
 * Tests for {@link PathTemplate#create(String)}.
 */
@Tag("io.undertow.testutils.category.UnitTest")
class PathTemplateCreateTests {

    private static Map<String, String> match(final PathTemplate template, final String requestPath) {
        final Map<String, String> pathParameters = new HashMap<>();
        assertTrue(template.matches(requestPath, pathParameters),
                () -> "Expected " + template.getTemplateString() + " to match '" + requestPath + "'");
        return pathParameters;
    }

    private static void assertDoesNotMatch(final PathTemplate template, final String requestPath) {
        final Map<String, String> pathParameters = new HashMap<>();
        assertFalse(template.matches(requestPath, pathParameters),
                () -> "Expected " + template.getTemplateString() + " not to match '" + requestPath + "'");
    }

    private static void assertParseFailure(final String input) {
        final RuntimeException exception = assertThrows(RuntimeException.class, () -> PathTemplate.create(input));
        assertNotNull(exception.getMessage(), "The parse failure should carry a message");
        assertTrue(exception.getMessage().contains("Could not parse URI template"),
                () -> "Unexpected message: " + exception.getMessage());
        assertTrue(exception.getMessage().contains(input),
                () -> "The message should identify the offending path: " + exception.getMessage());
    }

    @Test
    void nullInputIsRejected() {
        final IllegalArgumentException exception = assertThrows(IllegalArgumentException.class,
                () -> PathTemplate.create(null));

        assertNotNull(exception.getMessage());
        assertTrue(exception.getMessage().contains("Path must be specified"),
                () -> "Unexpected message: " + exception.getMessage());
    }

    @Test
    void emptyInputIsNormalizedToTheRootPath() {
        final PathTemplate template = PathTemplate.create("");

        assertEquals("/", template.getTemplateString());
        assertEquals("/", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertTrue(match(template, "/").isEmpty());
        assertDoesNotMatch(template, "");
        assertDoesNotMatch(template, "/foo");
    }

    @Test
    void missingLeadingSlashIsPrepended() {
        final PathTemplate literal = PathTemplate.create("foo/bar");
        assertEquals("/foo/bar", literal.getTemplateString());
        assertEquals("/foo/bar", literal.getBase());
        assertTrue(match(literal, "/foo/bar").isEmpty());

        final PathTemplate templated = PathTemplate.create("foo/{id}");
        assertEquals("/foo/{id}", templated.getTemplateString());
        assertEquals("/foo/", templated.getBase());
        assertEquals(Set.of("id"), templated.getParameterNames());
        assertEquals(Map.of("id", "42"), match(templated, "/foo/42"));

        final PathTemplate parameterOnly = PathTemplate.create("{id}");
        assertEquals("/{id}", parameterOnly.getTemplateString());
        assertEquals("/", parameterOnly.getBase());
        assertEquals(Set.of("id"), parameterOnly.getParameterNames());
        assertEquals(Map.of("id", "value"), match(parameterOnly, "/value"));
    }

    @Test
    void rootPathIsALiteralTemplate() {
        final PathTemplate template = PathTemplate.create("/");

        assertEquals("/", template.getTemplateString());
        assertEquals("/", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertTrue(match(template, "/").isEmpty());
        assertDoesNotMatch(template, "");
        assertDoesNotMatch(template, "/foo");
    }

    @Test
    void literalPathUsesTheWholePathAsBase() {
        final PathTemplate template = PathTemplate.create("/foo/bar");

        assertEquals("/foo/bar", template.getTemplateString());
        assertEquals("/foo/bar", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertTrue(match(template, "/foo/bar").isEmpty());
        assertDoesNotMatch(template, "/foo");
        assertDoesNotMatch(template, "/foo/bar/");
        assertDoesNotMatch(template, "/foo/baz");
    }

    @Test
    void literalPathsWithRepeatedOrTrailingSlashesArePreserved() {
        final PathTemplate doubled = PathTemplate.create("/foo//bar");
        assertEquals("/foo//bar", doubled.getBase());
        assertTrue(match(doubled, "/foo//bar").isEmpty());
        assertDoesNotMatch(doubled, "/foo/bar");

        final PathTemplate trailing = PathTemplate.create("/foo/");
        assertEquals("/foo/", trailing.getTemplateString());
        assertEquals("/foo/", trailing.getBase());
        assertTrue(match(trailing, "/foo/").isEmpty());
        assertDoesNotMatch(trailing, "/foo");
        assertDoesNotMatch(trailing, "/foo/bar");
    }

    @Test
    void singleTemplateParameter() {
        final PathTemplate template = PathTemplate.create("/foo/{id}");

        assertEquals("/foo/{id}", template.getTemplateString());
        assertEquals("/foo/", template.getBase());
        assertEquals(Set.of("id"), template.getParameterNames());
        assertEquals(Map.of("id", "123"), match(template, "/foo/123"));
        assertEquals(Map.of("id", ""), match(template, "/foo/"));
        assertDoesNotMatch(template, "/foo");
        assertDoesNotMatch(template, "/foo/123/bar");
    }

    @Test
    void multipleTemplateParameters() {
        final PathTemplate template = PathTemplate.create("/{a}/{b}");

        assertEquals("/{a}/{b}", template.getTemplateString());
        assertEquals("/", template.getBase());
        assertEquals(Set.of("a", "b"), template.getParameterNames());
        assertEquals(Map.of("a", "x", "b", "y"), match(template, "/x/y"));
        assertDoesNotMatch(template, "/x");
        assertDoesNotMatch(template, "/x/y/z");
    }

    @Test
    void templateParametersMixedWithLiteralSegments() {
        final PathTemplate template = PathTemplate.create("/foo/{id}/bar/{x}");

        assertEquals("/foo/{id}/bar/{x}", template.getTemplateString());
        assertEquals("/foo/", template.getBase());
        assertEquals(Set.of("id", "x"), template.getParameterNames());
        assertEquals(Map.of("id", "1", "x", "2"), match(template, "/foo/1/bar/2"));
        assertDoesNotMatch(template, "/foo/1/baz/2");
        assertDoesNotMatch(template, "/foo/1/bar");
    }

    @Test
    void templateWithTrailingSlashRequiresItToMatch() {
        final PathTemplate template = PathTemplate.create("/foo/{id}/");

        assertEquals("/foo/{id}/", template.getTemplateString());
        assertEquals("/foo/", template.getBase());
        assertEquals(Set.of("id"), template.getParameterNames());
        assertEquals(Map.of("id", "123"), match(template, "/foo/123/"));
        assertDoesNotMatch(template, "/foo/123");
        assertDoesNotMatch(template, "/foo/123/bar");
    }

    @Test
    void trailingSlashAfterParameterAtRoot() {
        final PathTemplate template = PathTemplate.create("/{a}/");

        assertEquals("/{a}/", template.getTemplateString());
        assertEquals("/", template.getBase());
        assertEquals(Set.of("a"), template.getParameterNames());
        assertEquals(Map.of("a", "x"), match(template, "/x/"));
        assertDoesNotMatch(template, "/x");
    }

    @Test
    void wildcardMatchesTheRemainingPath() {
        final PathTemplate template = PathTemplate.create("/foo/*");

        assertEquals("/foo/*", template.getTemplateString());
        assertEquals("/foo/*", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertEquals(Map.of("*", "a/b"), match(template, "/foo/a/b"));
        assertEquals(Map.of("*", ""), match(template, "/foo/"));
        assertDoesNotMatch(template, "/foo");
        assertDoesNotMatch(template, "/bar/a");
    }

    @Test
    void bareWildcardInputIsNormalizedToRootWildcard() {
        final PathTemplate template = PathTemplate.create("*");

        assertEquals("/*", template.getTemplateString());
        assertEquals("/*", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertEquals(Map.of("*", "anything/else"), match(template, "/anything/else"));
        assertEquals(Map.of("*", ""), match(template, "/"));
        assertDoesNotMatch(template, "");
    }

    @Test
    void wildcardInsideLiteralSegmentStartsWildcardBase() {
        final PathTemplate template = PathTemplate.create("/a*b");

        assertEquals("/a*b", template.getTemplateString());
        assertEquals("/a*", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertEquals(Map.of("*", "XYZ"), match(template, "/aXYZ"));
        assertDoesNotMatch(template, "/b/XYZ");
    }

    @Test
    void wildcardAfterTemplateParameter() {
        final PathTemplate template = PathTemplate.create("/{a}/*");

        assertEquals("/{a}/*", template.getTemplateString());
        assertEquals("/", template.getBase());
        assertEquals(Set.of("a"), template.getParameterNames());
        assertEquals(Map.of("a", "x", "*", "y/z"), match(template, "/x/y/z"));
        assertDoesNotMatch(template, "/x");
    }

    @Test
    void repeatedSlashAfterParameterIsIgnoredWhenMatching() {
        final PathTemplate template = PathTemplate.create("/foo/{id}//bar");

        assertEquals("/foo/{id}//bar", template.getTemplateString());
        assertEquals("/foo/", template.getBase());
        assertEquals(Set.of("id"), template.getParameterNames());
        assertEquals(Map.of("id", "1"), match(template, "/foo/1/bar"));
        assertDoesNotMatch(template, "/foo/1//bar");
    }

    @Test
    void duplicateParameterNamesAreReportedOnce() {
        final PathTemplate template = PathTemplate.create("/{id}/{id}");

        assertEquals("/", template.getBase());
        assertEquals(Set.of("id"), template.getParameterNames());
        assertEquals(Map.of("id", "b"), match(template, "/a/b"));
    }

    @Test
    void emptyParameterNameIsAccepted() {
        final PathTemplate template = PathTemplate.create("/{}/");

        assertEquals("/", template.getBase());
        assertEquals(Set.of(""), template.getParameterNames());
        assertEquals(Map.of("", "value"), match(template, "/value/"));
    }

    @Test
    void bracesInsideALiteralSegmentStayLiteral() {
        final PathTemplate template = PathTemplate.create("/foo{id}");

        assertEquals("/foo{id}", template.getTemplateString());
        assertEquals("/foo{id}", template.getBase());
        assertTrue(template.getParameterNames().isEmpty());
        assertTrue(match(template, "/foo{id}").isEmpty());
        assertDoesNotMatch(template, "/foo1");
    }

    @Test
    void templatePathsSortAfterComparableLiteralPaths() {
        final PathTemplate template = PathTemplate.create("/foo/{id}");
        final PathTemplate literal = PathTemplate.create("/foo/bar");

        assertTrue(template.compareTo(literal) > 0);
        assertTrue(literal.compareTo(template) < 0);
        assertNotEquals(template, literal);
    }

    @Test
    void unclosedParameterAtEndOfPathIsRejected() {
        assertParseFailure("/foo/{id");
    }

    @Test
    void textImmediatelyAfterParameterIsRejected() {
        assertParseFailure("/foo/{id}bar");
    }

    @Test
    void adjacentParametersAreRejected() {
        assertParseFailure("/{a}{b}");
    }

    @Test
    void queryStringImmediatelyAfterParameterIsRejected() {
        assertParseFailure("/foo/{id}?x");
    }
}
